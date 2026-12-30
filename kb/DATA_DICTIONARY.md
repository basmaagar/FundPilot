# FundPilot knowledge base: data dictionary (v0.4)

Files: `programs.json` (source of truth), `territories.json` (category A/B provinces, from arrete 3-54-25), `chunks.jsonl` (generated for retrieval), `eligibility.py` (rule checker), `validate_kb.py`, `build_chunks.py`, `test_eligibility.py`.
Rebuild: `python validate_kb.py && python build_chunks.py && python -m unittest test_eligibility`

## Rule format
`{id, text, hard, source, field, op, value}` or `{id, text, hard, source, any_of:[{field,op,value}]}`.
Optional: `derived` (field computed from the profile), `needs_check` (sources disagree or are thin).
- hard rule false -> ineligible; hard rule unevaluable (field missing) -> unknown; soft rules only add notes.
- `if_missing: "note"` on a hard rule: while the question has no answer the verdict is unchanged and the condition is listed as "to confirm"; once answered, the rule counts like any hard rule.
- Operators: `<  <=  >  >=  between  in  not_in  is_true  is_false  intersects`.
- Nodes can be nested: a leaf `{field, op, value}`, `{any_of: [nodes]}` or `{all_of: [nodes]}`. Three-valued logic: a missing field gives unknown, never a guess.

## Profile fields
| field | type | note |
|---|---|---|
| annual_turnover_mdh, amount_needed_mdh, project_cost_mdh | number | MDH = million MAD |
| own_contribution_pct | number | % of project cost |
| company_age_years | number | 0 if not yet created |
| company_creation_year, employees, planned_stable_jobs, age | number | |
| jobs_per_mdh | derived | planned_stable_jobs / project_cost_mdh |
| woman_manager | bool | derived from `sex` ("F"/"M") if absent |
| women_majority_capital, residence_abroad, has_received_public_support, is_innovative_startup, has_patent, cnss_registered | bool | |
| sector | enum | real_estate, fishing_deep_sea, agri_food, textile_leather, tourism, ict_digital, energy_green, health, education, crafts, industry, transport_logistics, other |
| employment_status | enum | employed, student, unemployed, self_employed |
| stage | enum | idea, poc_validated, prototype_mvp, launched, growing |
| turnover_band | enum | lt_1, 1_10, 10_200, 200_500, gt_500 (MDH): used only when `annual_turnover_mdh` is missing; a rule is settled only if the whole bracket passes or fails it |
| is_industry | derived | from `sector` (`INDUSTRY_YES`, `INDUSTRY_TO_CONFIRM` in `eligibility.py`): `industry` = yes; agri_food, textile_leather, crafts, energy_green, other = to confirm; the rest = no |
| type_principal, type_secondaire | programme | `kb/financement.py` `TYPES`: pret, garantie, subvention (premium included), pret_honneur, fonds_propres, concours, appui_non_financier; null when the source does not settle it (then `type_note`). Always with `type_source` (official) and `type_checked_on` |
| duree_min_mois, duree_max_mois | programme | credit length in months, null when no official page publishes it; with `duree_source` and `duree_checked_on`. Used only to sort (`DUREES` in `kb/financement.py`: short <= 12, medium 13-84, long > 84, FundPilot's own markers) |
| ou_deposer | programme | {fr, en, source, checked_on}: who receives the application; null ("non précisé") when the sources disagree or say nothing |
| autres_voies | top level | routes that are not programmes (crowdfunding, equity investors, own contribution): short text, official sources only |
| is_company | derived | true for sarl, sa, none_yet (company existing or being created); every other legal status = to confirm, never eligible by default |
| legal_status | enum | none_yet, auto_entrepreneur, personne_physique, sarl, sa, cooperative, association, other |
| purpose | enum | working_capital, equipment, expansion, creation, consulting_support |
| priority_groups | list | rural, young_woman, no_diploma, disability, neet |
| returned_resident | bool | Moroccan who returned permanently (MDM Invest) |
| province | text | one of territories.json, or `other`; derives `province_category` (A / B / none) |
| debt_ratio | number | debt ratio before the new credit (CapAccess: 5 or less) |
| large_company_capital_pct | number | % of capital held by a company with turnover above 200 MDH (TPME decree) |
| has_public_shareholder | bool | public body or public enterprise among shareholders (TPME decree) |

## Program record
id, tier (core/extended), name, name_fr, institution, instrument, summary, terms[], funding_min/max_mdh, project_size_min/max_mdh, regions, sectors_included/excluded, applicant_types, eligibility_rules[], benefit_modifiers[{text,if,source}], required_documents{status: official/unverified/unknown, items, source?}, how_to_apply, deadline{type,date,note}, contact{website,phone,address,email,submission_channel}, sources[{source_id,supports}], conflicts[], to_verify[], last_checked,
**verification{status, checked_on, official_sources[], notes}**: `verified_official` (read on the operator's site or in the legal text), `partly_verified` (programme confirmed, some terms from secondary sources), `unconfirmed_on_operator_page` (terms not confirmed by the operator; the UI shows a warning).

Optional: `delai{days, quoi{fr,en}, detail{fr,en}, au_demandeur, source}`: the processing time a source announces, **the single source for every screen**
(Concept, Piste, e-mail). `quoi` says who answers whom, `days` is calendar days (null when the source says that no time is set), `au_demandeur` is true only when it is the
answer to the applicant. No `delai`: our sources announce none, and the interface says so.

Optional: `response_delay_days` + `response_delay_source` (a source id): calendar days between the applicant's complete filing and the answer
**to the applicant**, only where that source states it. Used by the application tracker (`services/tracker.py`) for the overdue warning; without it there
is no warning. Not filled when the only stated delay covers one internal step (Tamwilcom answering the bank: Damane Express, CapAccess, Ilayki Invest).

## Rules of the KB
- Every fact traces to a source id with a date and a reliability tier: `official_operator`, `official_legal`, `official_government_portal`, `official_regional`, `official_regional_outdated`, `partner_bank_brochure` (a bank that sells the product, or a brochure made for it; may be undated), `international_institution` (e.g. IFC; secondary for product terms), `press`. Commercial comparison sites are not used.
- Where sources disagree the conflict is recorded in `conflicts` and the newer official kit wins in `terms`.
- `contact.email` stays null unless `contact.email_source` names an official source that prints it (the validator checks).

## funding_type (v0.4, per program)
`grant`, `subsidy`, `loan`, `guaranteed_loan`, `honour_loan`, `investment_premium`, `hiring_incentive` (`equity` and `crowdfunding` are
reserved for later). It selects the **document family** of `standard_documents.json` (`bank_credit`, `grant_or_subsidy`,
`company_file`, `administrative`) and, later, the dossier template.

## application_requirements (per program; document model new in v0.4)
`{channel_type, channel_note, documents_status, documents[], forms[], extra_inputs_fr[], steps_fr[], extra_fields[], ask_operator[], documents_research{}}`
- `documents_status`: `published` (an official list exists: at least one `official` document), `partly_published` (parts of an official
  list, or a list reported consistently), `unpublished` (no official list found: nothing is labelled official).
- `documents[]`: `{id, label, label_fr, required, applies_to[], confidence, source, source_label, made_by, quote?}`
  - `id` is a canonical id of `standard_documents.json` (the same document has the same id in every program).
  - `confidence`: `official` (operator or State; its `source` must be an official source), `partner_or_secondary` (bank brochure, partner page,
    press, unofficial guide; `source` required), `typical` (not found for this program; no source).
  - `applies_to`: `all`, `company` (SARL/SA), `auto_entrepreneur`, `cooperative`, `association`.
  - `made_by`: `applicant` (the user has or obtains it), `fundpilot` (drafted by the dossier agent), `program_form` (operator's own form).
- `forms[]`: forms found for the program `{name_fr, url, fields_summary}` (most operators publish none).
- `documents_research`: `{checked_on, not_found[]}` what was searched for and not found (2026-12-09).
- **Resolution at run time** (`kb/documents.py`): the program's documents for the applicant's legal status, then, when the program is not
  `published`, the standard "most demanded" documents of its family, tagged `typical`. Documents that only exist for a running business
  (`needs_activity`) are not added for a business that is not created yet.

## standard_documents.json (v0.4)
`documents[]` (canonical vocabulary: id, group, label, label_fr, applies_to, made_by, template, needs_activity), `families{}` (standard lists),
`funding_family{}` (funding_type -> family). `made_by: fundpilot` documents are the ones the dossier agent will write (Word, in French).

## Research files (v0.4)
`kb/research/<program>.json`: the raw findings per program (documents with source, quote and confidence, forms, steps, what was not found).
`python merge_research.py` rebuilds the document part of `programs.json` from them.