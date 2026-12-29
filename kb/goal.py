"""Goal-based funding routes. Deterministic: no LLM decides eligibility, amounts or the order.

The user states a goal (what the money is for, how much it costs, how much is needed) and one sorting criterion.
FundPilot then
  1. keeps the programmes that fit the goal and drops the ones the rules engine says the user cannot get (with the reason),
  2. works out, from the figures in programs.json, how much each programme can bring toward the goal,
  3. adds the combinations that a source explicitly allows (COMBINATIONS, one source per rule) and warns about the ones a source
     restricts (CAUTIONS),
  4. sorts the routes by the chosen criterion and explains each one.

Everything is written in French (default) or English: pass lang="fr" | "en". Texts that come from the knowledge base are
translated through kb/texts_fr.json; a text with no translation stays in English, it is never guessed.

Two groups are always kept apart: routes the user is eligible for, and routes that need more information first. A route that
needs information is never ranked above an eligible one just because it promises more.

Every figure comes from this file and programs.json. "Up to" is written wherever a figure is a ceiling. The FITS and MONEY tables are
FundPilot's reading of the knowledge base, with the source of every processing time; re-check them first when a programme changes
(python -m unittest kb.test_goal fails if a programme id disappears).
"""
import json
from datetime import date
from pathlib import Path

from kb import documents as kbdocs
from kb import eligibility as elig
from kb import financement as fin

LANGS = ("fr", "en")
RESEARCHED_ON = "2026-12-21"            # when the processing times, combinations and notices below were last checked

CRITERIA = {"amount": "Largest amount", "cost": "Lowest cost", "paperwork": "Least paperwork", "speed": "Fastest"}
CRITERIA_FR = {"amount": "Montant le plus élevé", "cost": "Coût le plus bas", "paperwork": "Moins de papiers", "speed": "Le plus rapide"}

GOALS = {
    "creation": "Start a new business",
    "equipment": "Buy equipment or invest",
    "expansion": "Grow an existing business",
    "working_capital": "Working capital",
    "innovation": "Develop an innovative or technology project",
    "hiring": "Hire employees",
    "consulting": "Pay for consulting or advisory support",
    "green": "Renewable energy project",
}
GOALS_FR = {
    "creation": "Créer une entreprise",
    "equipment": "Acheter des équipements ou investir",
    "expansion": "Développer une entreprise existante",
    "working_capital": "Fonds de roulement",
    "innovation": "Développer un projet innovant ou technologique",
    "hiring": "Recruter des salariés",
    "consulting": "Financer du conseil ou de l'accompagnement",
    "green": "Projet d'énergie renouvelable",
}

# What each goal means for the rules engine (the 'purpose' field of the profile); None = the field is left unset.
GOAL_TO_PURPOSE = {"creation": "creation", "equipment": "equipment", "expansion": "expansion",
                   "working_capital": "working_capital", "innovation": None, "hiring": None,
                   "consulting": "consulting_support", "green": "equipment"}

# Which goals each programme is meant for (from its summary and terms in programs.json).
FITS = {
    "intelaka": {"creation", "equipment", "expansion", "working_capital"},
    "damane_express": {"creation", "equipment", "expansion", "working_capital"},
    "ilayki_invest": {"equipment", "expansion"},
    "indh_entrepreneurship": {"creation", "equipment"},
    "tech_start": {"innovation", "creation"},
    "charte_tpme": {"equipment", "expansion", "hiring"},
    "tech_boost": {"innovation"},
    "mdm_invest": {"creation", "equipment", "expansion"},
    "pact_maroc_pme": {"consulting"},
    "tahfiz_anapec": {"hiring"},
    "capaccess": {"expansion", "equipment"},
    "start_tpe": {"working_capital"},
    "green_invest": {"green", "equipment"},
    "istitmar_tpe": {"creation", "equipment", "expansion"},
    "istitmar_pme": {"equipment", "expansion"},
}

# How much each programme can bring, what it costs, how long it takes. (fr, en) pairs.
# kind: grant (not repaid), loan (a credit the programme helps obtain), honour (interest-free personal loan), tax (charge relief).
# cost_tier: 0 not repaid, 1 interest-free, 2 guarantee without fee (the bank still sets its rate), 3 priced credit, 4 a fee or rate not stated.
# days: processing time ONLY where a source states one (None = not published, never guessed); time_src says where it comes from.
MONEY = {
    "tech_start": dict(kind="grant", share=0.80, cap=0.2, cost_tier=0,
                       cost=("Non remboursable : 80 % du programme, jusqu'à 200 000 MAD (400 000 avec un brevet).",
                             "Non-repayable: 80% of the programme, up to 200,000 MAD (400,000 with a patent).")),
    "indh_entrepreneurship": dict(kind="grant", share=0.90, cap=0.1, cost_tier=0,
                                  cost=("Non remboursable : jusqu'à 100 000 DH, 90 % du coût au plus (200 000 DH pour une coopérative ou un projet solidaire).",
                                        "Non-repayable: up to 100,000 DH, at most 90% of the cost (200,000 DH for a cooperative or solidarity project).")),
    "mdm_invest": dict(kind="grant", share=0.10, cap=5.0, cost_tier=0,
                       cost=("Non remboursable : 10 % du projet, jusqu'à 5 MDH ; versé après la réalisation du projet.",
                             "Non-repayable: 10% of the project, up to 5 MDH; paid after the project is completed.")),
    "istitmar_tpe": dict(kind="grant", share=0.30, cap=2.0, cost_tier=0,
                         cost=("Prime non remboursable : 30 % de l'investissement, jusqu'à 2 MDH (1,5 MDH selon la même page pour un projet à caractère technologique prioritaire).",
                               "Non-repayable premium: 30% of the investment, up to 2 MDH (1.5 MDH according to the same page for a priority technological project).")),
    "istitmar_pme": dict(kind="grant", share=0.20, cap=10.0, cost_tier=0,
                         cost=("Prime non remboursable : 20 % de l'investissement, jusqu'à 10 MDH ; des appuis de 10 % (projet technologique) et 5 % (hors axe Tanger-Casablanca) existent, non comptés ici.",
                               "Non-repayable premium: 20% of the investment, up to 10 MDH; supplements of 10% (technological project) and 5% (outside the Tangier-Casablanca axis) exist, not counted here.")),
    "charte_tpme": dict(kind="grant", share=0.30, cap=None, cost_tier=0,
                        cost=("Primes non remboursables : jusqu'à 30 % de l'investissement primable (primes emploi, territoriale et activités prioritaires cumulées).",
                              "Non-repayable premiums: up to 30% of the primable investment (job, territorial and priority-activity premiums combined)."),
                        time=("Aucun délai de traitement n'est fixé par le décret : les dossiers sont retenus selon leur date de réception, dans la limite des crédits (art. 16).",
                              "The decree sets no processing time: files are selected by date of receipt, within the available budget (Art. 16)."),
                        time_src="décret 2-25-342, art. 16"),
    "pact_maroc_pme": dict(kind="grant", share=0.80, cap=2.4, cost_tier=0,
                           cost=("Subvention de 50 % à 90 % du coût du conseil selon la ligne (jusqu'à 2,4 MDH).",
                                 "Subsidy of 50% to 90% of the consulting cost depending on the line (up to 2.4 MDH).")),
    "tech_boost": dict(kind="honour", share=0.80, cap=0.5, cost_tier=1,
                       cost=("Sans intérêt et sans garantie : jusqu'à 80 % des coûts éligibles, jusqu'à 500 000 DH.",
                             "Interest-free and no collateral: up to 80% of eligible costs, up to 500,000 DH.")),
    "start_tpe": dict(kind="honour", share=None, cap=0.05, fixed=0.05, cost_tier=1,
                      cost=("Prêt d'honneur jusqu'à 50 000 DH, sans intérêt (20 % au plus du crédit d'investissement garanti ; remboursement in fine après 5 ans).",
                            "Honour loan up to 50,000 DH, interest-free (at most 20% of the guaranteed investment credit; repaid in fine after 5 years).")),
    "intelaka": dict(kind="loan", credit_from_risk=1.2, rate=0.80, cost_tier=2, days=21,
                     cost=("La garantie est gratuite. La banque fixe son propre taux (2 % est annoncé mais non confirmé par l'organisme).",
                           "The guarantee is free. The bank sets its own interest rate (2% is reported but not confirmed by the operator)."),
                     time=("Réponse de la banque sous 3 semaines au plus après le dépôt d'un dossier complet (annoncé au lancement du programme ; presse, 2020).",
                           "Answer from the bank within 3 weeks at most after a complete file (announced when the programme launched; press, 2020)."),
                     time_src="medias24.com, « Tout savoir sur le programme intégré de financement des entreprises », 2020"),
    "damane_express": dict(kind="loan", credit_from_risk=2.0, rate=0.75, cost_tier=4, days=2,
                           cost=("Commission de garantie : 0,5 % (crédit de 12 mois ou moins) ou 1,5 % forfaitaire (plus long), hors TVA, minimum 200 DH ; la banque y ajoute ses intérêts.",
                                 "Guarantee fee: 0.5% (credit of 12 months or less) or 1.5% flat (longer), excl. VAT, minimum 200 DH; the bank adds its interest."),
                           time=("Sous 48 heures au plus, par échange électronique avec le prêteur.", "Within 48 hours at most through the lender."),
                           time_src="Tamwilcom (base de connaissances)"),
    "ilayki_invest": dict(kind="loan", share=0.40, cap=5.0, cost_tier=3, days=21,
                          cost=("2 % par an sur la part Ilayki Invest (hors TVA) ; le taux de la banque est négocié.",
                                "2% a year on the Ilayki Invest share (excl. VAT); the bank's rate is negotiated."),
                          time=("15 jours ouvrables au plus après réception du dossier complet (rapporté par la presse d'après la note de Tamwilcom ; produit fusionné dans Tamwil Moumtaz le 19 novembre 2026 : à reconfirmer).",
                                "15 business days at most after a complete file (reported by the press from Tamwilcom's note; product merged into Tamwil Moumtaz on 19 November 2026: confirm)."),
                          time_src="lematin.ma, « Entrepreneuriat : le détail de l'offre de financement Ilayki Invest »"),
    "capaccess": dict(kind="loan", share=None, cap=90.0, cost_tier=4, days=14,
                      cost=("Taux « attractifs », sans chiffre publié.", "Rates are described as 'attractive' with no published figure."),
                      time=("10 jours ouvrables (environ 14 jours) après un dossier complet.", "10 business days (about 14 days) after a complete file."),
                      time_src="Tamwilcom (base de connaissances)"),
    "green_invest": dict(kind="loan", share=0.40, cap=10.0, cost_tier=4,
                         cost=("Taux non indiqué dans nos sources ; le programme a été fusionné dans Tamwil Moumtaz le 19 novembre 2026.",
                               "Rate not stated in our sources; the programme was merged into Tamwil Moumtaz on 19 November 2026.")),
    "tahfiz_anapec": dict(kind="tax", cost_tier=0,
                          cost=("Exonération d'impôt sur le revenu des salaires jusqu'à 10 000 DH pour cinq salariés au plus pendant 24 mois, et part patronale CNSS prise en charge par l'État.",
                                "Income-tax exemption on salaries up to 10,000 DH for up to five employees for 24 months, plus State-paid employer CNSS share.")),
}

# Combinations a source explicitly describes. status: required (the second only exists together with the first) or allowed.
COMBINATIONS = [
    {"a": "intelaka", "b": "start_tpe", "status": "required",
     "fr": "Start-TPE est réservé aux entreprises qui détiennent un crédit bancaire d'au plus 300 000 DH garanti par un programme Intelak ; c'est l'un des trois produits du programme Intelaka.",
     "en": "Start-TPE is only for businesses that hold a bank credit of up to 300,000 DH guaranteed by an Intelak programme; it is one of the three Intelaka products.",
     "source": "base de connaissances (start_tpe) ; finances.gov.ma, « Garantie des financements »"},
    {"a": "capaccess", "b": "charte_tpme", "status": "allowed",
     "fr": "CapAccess « peut être combiné avec les subventions d'investissement de l'État pour les entreprises éligibles ».",
     "en": "CapAccess 'can be combined with State investment grants for eligible companies'.",
     "source": "base de connaissances (capaccess)"},
]

# Restrictions a source states. They are shown as a warning on each route concerned: they do not forbid, they say what to check.
_ART8_FR = ("le décret exclut les projets déjà couverts par une convention d'investissement conclue avec l'État dans le cadre d'un autre "
            "dispositif aux avantages similaires (art. 8) : demandez au CRI si ce cumul est possible")
_ART8_EN = ("the decree excludes projects already under an investment agreement with the State under another scheme with similar benefits "
            "(Art. 8): ask the CRI whether this combination is possible")
CAUTIONS = [
    {"ids": ["charte_tpme", "tech_start"], "fr": _ART8_FR, "en": _ART8_EN, "source": "décret 2-25-342, art. 8"},
    {"ids": ["charte_tpme", "mdm_invest"], "fr": _ART8_FR, "en": _ART8_EN, "source": "décret 2-25-342, art. 8"},
    {"ids": ["charte_tpme", "istitmar_tpe"], "fr": _ART8_FR, "en": _ART8_EN, "source": "décret 2-25-342, art. 8"},
    {"ids": ["charte_tpme", "istitmar_pme"], "fr": _ART8_FR, "en": _ART8_EN, "source": "décret 2-25-342, art. 8"},
    {"ids": ["charte_tpme", "tahfiz_anapec"],
     "fr": "la prime pour emplois stables ne couvre pas les emplois qui bénéficient d'une subvention directe de l'État au titre d'un autre dispositif (art. 1) : vérifiez si l'exonération Tahfiz est concernée",
     "en": "the stable-job premium does not cover jobs that already receive a direct State subsidy under another scheme (Art. 1): check whether the Tahfiz exemption counts",
     "source": "décret 2-25-342, art. 1"},
]

_MERGE = {"fr": "attention : Ilayki Invest, MDM Invest et Green Invest ont été fusionnés dans « Tamwil Moumtaz » le 19 novembre 2026 (cofinancement à 2 % sur la part de Tamwilcom, plafond 15 MDH, projets dès 100 000 MAD ; presse : La Vie éco, Industries.ma). Les conditions de cette fiche ne sont peut-être plus à jour : confirmez auprès de Tamwilcom.",
          "en": "warning: Ilayki Invest, MDM Invest and Green Invest were merged into 'Tamwil Moumtaz' on 19 November 2026 (co-financing at 2% on Tamwilcom's share, ceiling 15 MDH, projects from 100,000 MAD; press: La Vie éco, Industries.ma). The terms on this card may be out of date: confirm with Tamwilcom."}
# A note shown on the route of one programme.
NOTES = {
    "charte_tpme": {"fr": "cumulable avec les dispositifs mis en place par les régions (art. 19) ; les trois primes ensemble ne dépassent pas 30 % (art. 12)",
                    "en": "can be combined with the schemes set up by the regions (Art. 19); the three premiums together are capped at 30% (Art. 12)"},
    "ilayki_invest": _MERGE, "mdm_invest": _MERGE, "green_invest": _MERGE,
}

M = {  # message templates: (fr, en)
    "met": ("toutes les règles obligatoires sont remplies", "all the hard rules are met"),
    "confirm": ("à confirmer : {x}", "still to confirm: {x}"),
    "unchecked": ("une règle n'a pas pu être vérifiée", "a rule could not be checked"),
    "cover": (" ({p} % des {n} MDH à financer)", " ({p}% of the {n} MDH needed)"),
    "applies": ("vous concerne : {b}", "applies to you: {b}"),
    "docs_none": ("{n} documents attendus, aucun confirmé par l'organisme", "{n} documents expected, none confirmed by the operator"),
    "docs_some": ("{n} documents attendus, dont {o} confirmés par l'organisme", "{n} documents expected, {o} confirmed by the operator"),
    "docs_pub": ("{n} documents, d'après la liste officielle de l'organisme", "{n} documents, from the operator's own list"),
    "deadline": ("échéance {d} ({n} jours restants)", "deadline {d} ({n} days left)"),
    "unconf": ("attention : ces conditions ne sont pas confirmées sur la page de l'organisme", "warning: these terms are not confirmed on the operator's own page"),
    "partly": ("certaines conditions viennent de sources secondaires", "some terms come from secondary sources"),
    "combo": ("combinaison : {t} (source : {s})", "combination: {t} (source: {s})"),
    "together": ("ensemble : jusqu'à {a} MDH ({p} % des {n} MDH à financer)", "together up to {a} MDH ({p}% of the {n} MDH needed)"),
    "prereq": ("nécessite un préalable qui n'est pas disponible pour vous : {t}", "needs a prerequisite that is not available to you: {t}"),
    "notpub": ("Délai de traitement non publié dans nos sources.", "Processing time not published in our sources."),
    "caution": ("à vérifier si vous cumulez avec {n} : {t} (source : {s})", "check if you combine with {n}: {t} (source: {s})"),
    "passed": ("échéance dépassée ({d})", "deadline passed ({d})"),
    "tax": ("Allègement d'impôt et de cotisations sur les salaires : ce n'est pas une somme forfaitaire.", "Tax and CNSS relief on the salaries: not a lump sum."),
    "fixed": ("un prêt d'honneur forfaitaire de {v} MDH au plus", "a fixed honour loan of up to {v} MDH"),
    "guar": ("une garantie de {r} % avec un plafond de risque de {c} MDH permet d'obtenir un crédit bancaire d'environ {l} MDH au plus (calcul : plafond ÷ taux de garantie)",
             "a guarantee of {r}% with a risk ceiling of {c} MDH helps secure a bank credit of up to about {l} MDH (derived: ceiling / guarantee rate)"),
    "joint": ("un crédit conjoint d'au moins 3 MDH : une tranche bancaire senior (au moins deux tiers) et une tranche junior (au plus un tiers, jusqu'à 30 MDH)",
              "a joint credit of at least 3 MDH: a bank senior tranche (at least two thirds) and a junior tranche (at most one third, up to 30 MDH)"),
    "share": ("jusqu'à {p} % des {c} MDH", "up to {p}% of the {c} MDH"),
    "capped": (", plafonné à {c} MDH", ", capped at {c} MDH"),
    "src": (" (source : {s})", " (source: {s})"),
}
TRUST = ["verified_official", "partly_verified", "unconfirmed_on_operator_page"]      # best first
DOC_TAG = {"official": ("confirmé par l'organisme", "confirmed by the operator"),
           "partner_or_secondary": ("rapporté, non officiel", "reported, not official"),
           "typical": ("document usuel, non confirmé", "usual document, not confirmed")}
_FR = None


def _i(lang):
    if lang not in LANGS:
        raise ValueError("lang must be 'fr' or 'en'")
    return LANGS.index(lang)


def t(key, lang, **kw):
    return M[key][_i(lang)].format(**kw)


def pick(pair, lang):
    return pair[_i(lang)]


def fr_texts():
    global _FR
    if _FR is None:
        _FR = json.loads((Path(__file__).parent / "texts_fr.json").read_text(encoding="utf-8"))
    return _FR


def kbtext(kind, s, lang):
    """A knowledge-base text in the language asked; English if no translation exists."""
    return fr_texts().get(kind, {}).get(s, s) if lang == "fr" else s


def fieldname(f, lang):
    if lang == "fr":
        return fr_texts()["fields"].get(f, f)
    try:
        from agents import schema
        return schema.LABEL.get(f, f)
    except Exception:
        return f


def goal_label(k, lang="fr"):
    return (GOALS_FR if lang == "fr" else GOALS)[k]


def crit_label(k, lang="fr"):
    return (CRITERIA_FR if lang == "fr" else CRITERIA)[k]


def pname(program, lang):
    return (program.get("name_fr") or program["name"]) if lang == "fr" else program["name"]


def fmt(x, lang="fr"):
    s = f"{x:,.3f}".rstrip("0").rstrip(".") if x < 1 else f"{x:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", " ").replace(".", ",") if lang == "fr" else s


def build_profile(goal, base=None):
    """Profile for the rules engine: the user's profile plus what the goal says. Goal values win over older ones."""
    p = dict(base or {})
    cost, need = goal.get("cost_mdh"), goal.get("need_mdh")
    if cost is not None:
        p["project_cost_mdh"] = cost
    if need is not None:
        p["amount_needed_mdh"] = need
    if cost and need is not None:
        p["own_contribution_pct"] = round(max(0.0, (cost - need) / cost * 100), 1)
    purpose = GOAL_TO_PURPOSE.get(goal.get("goal"))
    if purpose:
        p["purpose"] = purpose
    if goal.get("goal") == "hiring" and goal.get("jobs"):
        p["planned_stable_jobs"] = goal["jobs"]
    if goal.get("goal") == "green":
        p["sector"] = "energy_green"
    return {k: v for k, v in p.items() if v is not None}


def amount_for(pid, program, goal, profile, lang="fr"):
    """-> (MDH the programme can bring toward the goal, or None if it is not a lump sum; the working in words, 'up to')."""
    m = MONEY[pid]
    cost, need = goal.get("cost_mdh") or 0.0, goal.get("need_mdh") or 0.0
    kind = m["kind"]
    if kind == "tax":
        return None, t("tax", lang)
    if "fixed" in m:
        v = min(m["fixed"], cost or m["fixed"])
        return v, t("fixed", lang, v=fmt(m["fixed"], lang))
    if "credit_from_risk" in m:
        rate = m["rate"]
        if profile.get("woman_manager") or profile.get("sex") == "F" or profile.get("residence_abroad"):
            rate = {"intelaka": 0.85, "damane_express": 0.80}.get(pid, rate)
        v = min(need, m["credit_from_risk"] / rate)
        return v, t("guar", lang, r=int(rate * 100), c=fmt(m["credit_from_risk"], lang), l=fmt(m["credit_from_risk"] / rate, lang))
    if pid == "capaccess":
        return min(need, m["cap"]), t("joint", lang)
    if pid == "tech_start" and profile.get("has_patent"):
        cap = 0.4
    elif pid == "indh_entrepreneurship" and profile.get("legal_status") in ("cooperative", "association"):
        cap = 0.2
    else:
        cap = m["cap"]
    v = m["share"] * cost
    if cap is not None:
        v = min(v, cap)
    v = min(v, cost or v)
    why = t("share", lang, p=int(round(m["share"] * 100)), c=fmt(cost, lang)) + (t("capped", lang, c=fmt(cap, lang)) if cap is not None else "")
    return v, why


def paperwork(program, profile):
    docs = kbdocs.resolve(program, profile)
    asked = [d for d in docs if d.get("required") is not False]
    confirmed = [d for d in asked if d.get("confidence") == "official"]
    return {"count": len(asked), "official": len(confirmed), "docs": asked,
            "status": program["application_requirements"]["documents_status"]}


def _days_left(program, today):
    d = program.get("deadline") or {}
    if not d.get("date") or d.get("type") in ("rolling", "unknown"):
        return None
    try:
        return (date.fromisoformat(d["date"]) - today).days
    except ValueError:
        return None


def single_route(pid, program, result, goal, profile, today, lang="fr"):
    amount, how = amount_for(pid, program, goal, profile, lang)
    need = goal.get("need_mdh") or 0.0
    m = MONEY[pid]
    pw = paperwork(program, profile)
    days = _days_left(program, today)
    reasons = []
    if result["verdict"] == "eligible":
        reasons.append(t("met", lang))
    else:
        asks = sorted({fieldname(n, lang) for x in result["unknown"] for n in x.get("needs", [])})
        asks += [kbtext("rules", x["text"], lang) for x in result["unknown"] if not x.get("needs")]      # tout est répondu, mais c'est à l'organisme de trancher
        reasons.append(t("confirm", lang, x=", ".join(asks) if asks else t("unchecked", lang)))
    if amount is not None:
        cover = t("cover", lang, p=min(100, round(amount / need * 100)), n=fmt(need, lang)) if need and amount else ""
        reasons.append(how[0].upper() + how[1:] + cover)
    else:
        reasons.append(how)
    for b in result["benefits"]:
        reasons.append(t("applies", lang, b=kbtext("benefits", b, lang)))
    if pw["status"] != "published":
        reasons.append(t("docs_some", lang, n=pw["count"], o=pw["official"]) if pw["official"] else t("docs_none", lang, n=pw["count"]))
    else:
        reasons.append(t("docs_pub", lang, n=pw["count"]))
    if days is not None:
        reasons.append(t("deadline", lang, d=program["deadline"]["date"], n=days))
    if result["verification"] == "unconfirmed_on_operator_page":
        reasons.append(t("unconf", lang))
    elif result["verification"] == "partly_verified":
        reasons.append(t("partly", lang))
    if pid in NOTES:
        reasons.append(NOTES[pid][lang])
    time = pick(m["time"], lang) if m.get("time") else t("notpub", lang)
    if m.get("time_src"):
        time += t("src", lang, s=m["time_src"])
    return {"ids": [pid], "name": pname(program, lang), "verdict": result["verdict"], "amount": amount, "amount_how": how,
            "cost_tier": m["cost_tier"], "cost": pick(m["cost"], lang), "docs": pw["count"], "doc_items": pw["docs"],
            "days": m.get("days"), "time": time, "reasons": reasons, "verification": result["verification"], "benefits": result["benefits"],
            "unknown_fields": sorted({n for x in result["unknown"] for n in x.get("needs", [])}),
            "kind": m["kind"], "deadline_days": days, "parts": [], "types": fin.types_of(program), "duration": fin.duration_of(program), "programs": [program]}


def merge_routes(r1, r2, combo, goal, lang="fr"):
    need = goal.get("need_mdh") or 0.0
    cost = goal.get("cost_mdh") or need
    amounts = [x["amount"] for x in (r1, r2) if x["amount"] is not None]
    amount = min(sum(amounts), cost) if amounts else None
    ids = {d["id"]: d for d in r1["doc_items"] + r2["doc_items"]}
    days = [x["days"] for x in (r1, r2) if x["days"] is not None]
    verdict = "eligible" if r1["verdict"] == r2["verdict"] == "eligible" else "unknown"
    unknown = sorted(set(r1["unknown_fields"]) | set(r2["unknown_fields"]))
    colon = " : " if lang == "fr" else ": "
    reasons = [t("combo", lang, t=combo[lang], s=combo["source"])]
    reasons += [f"{x['name']}{colon}{x['amount_how']}" for x in (r1, r2) if x["amount"] is not None]
    if amount is not None and need:
        reasons.append(t("together", lang, a=fmt(amount, lang), p=min(100, round(amount / need * 100)), n=fmt(need, lang)))
    if verdict != "eligible":
        reasons.append(t("confirm", lang, x=", ".join(sorted({fieldname(n, lang) for n in unknown}))))
    return {"ids": r1["ids"] + r2["ids"], "name": f"{r1['name']} + {r2['name']}", "verdict": verdict, "amount": amount,
            "amount_how": " ; ".join(f"{x['name']}{colon}{x['amount_how']}" for x in (r1, r2)),
            "cost_tier": max(r1["cost_tier"], r2["cost_tier"]), "cost": f"{r1['name']}{colon}{r1['cost']} {r2['name']}{colon}{r2['cost']}",
            "docs": len(ids), "doc_items": list(ids.values()),
            "days": max(days) if len(days) == 2 else None,             # one unknown part makes the whole time unknown
            "time": " / ".join(f"{x['name']}{colon}{x['time']}" for x in (r1, r2)), "reasons": reasons,
            "verification": max((r1["verification"], r2["verification"]), key=lambda v: TRUST.index(v) if v in TRUST else len(TRUST)),
            "benefits": r1["benefits"] + r2["benefits"], "unknown_fields": unknown, "kind": "combo", "deadline_days": None,
            "parts": [r1, r2], "programs": r1["programs"] + r2["programs"], "duration": fin.duration_of(*r1["programs"], *r2["programs"]), "types": list(dict.fromkeys(r1["types"] + r2["types"]))}


def sort_key(route, criterion):
    """Ascending sort key. Unknown values go last; ties fall back to the lowest cost, then the largest amount, then the name."""
    amt = route["amount"] if route["amount"] is not None else -1.0
    base = (route["cost_tier"], -amt, route["name"])
    if criterion == "amount":
        return (-amt, route["cost_tier"], route["name"])
    if criterion == "cost":
        return base
    if criterion == "paperwork":
        return (route["docs"],) + base
    if criterion == "speed":
        d = route["days"]
        return (d is None, d if d is not None else 0) + base
    raise ValueError("unknown criterion " + str(criterion))


def candidates(goal, base_profile=None, kb=None, today=None, lang="fr"):
    """Programmes that fit the goal and that nothing rules out yet -> ({id: rules-engine result}, [left-out {name, reason}])."""
    kb = kb or elig.load_kb()
    today = today or date.today()
    profile = build_profile(goal, base_profile)
    progs = {p["id"]: p for p in kb["programs"]}
    results = {r["program_id"]: r for r in elig.evaluate_all(profile, kb)}
    keep, out = {}, []
    for pid, goals in FITS.items():
        if pid not in progs or goal.get("goal") not in goals:
            continue
        r = results[pid]
        days = _days_left(progs[pid], today)
        name = pname(progs[pid], lang)
        if r["verdict"] == "ineligible":
            out.append({"program_id": pid, "name": name, "reason": " ; ".join(kbtext("rules", x["text"], lang) for x in r["unmet"]), "types": fin.types_of(progs[pid])})
        elif days is not None and days < 0:
            out.append({"program_id": pid, "name": name, "reason": t("passed", lang, d=progs[pid]["deadline"]["date"]), "types": fin.types_of(progs[pid])})
        else:
            keep[pid] = r
    return keep, out


def rank_routes(goal, base_profile=None, criterion="amount", kb=None, today=None, lang="fr"):
    """-> {profile, eligible: [route], to_confirm: [route], excluded: [{name, reason}], criterion}."""
    if criterion not in CRITERIA:
        raise ValueError("unknown criterion " + str(criterion))
    _i(lang)
    kb = kb or elig.load_kb()
    today = today or date.today()
    profile = build_profile(goal, base_profile)
    progs = {p["id"]: p for p in kb["programs"]}
    keep, excluded = candidates(goal, base_profile, kb, today, lang)
    singles = {pid: single_route(pid, progs[pid], r, goal, profile, today, lang) for pid, r in keep.items()}
    for c in CAUTIONS:                                               # a restriction is shown on every route it concerns
        for pid in c["ids"]:
            other = next((x for x in c["ids"] if x != pid), None)
            if pid in singles and other in singles:
                singles[pid]["reasons"].append(t("caution", lang, n=pname(progs[other], lang), t=c[lang], s=c["source"]))
    routes = []
    required_b = {c["b"] for c in COMBINATIONS if c["status"] == "required"}
    for pid, route in singles.items():
        if pid in required_b:
            need = next(c for c in COMBINATIONS if c["b"] == pid and c["status"] == "required")
            if need["a"] not in singles:
                route["reasons"].append(t("prereq", lang, t=need[lang]))
                route["verdict"] = "unknown"
            else:
                continue                                  # only offered inside its combination
        routes.append(route)
    for c in COMBINATIONS:
        if c["a"] in singles and c["b"] in singles:
            routes.append(merge_routes(singles[c["a"]], singles[c["b"]], c, goal, lang))
    key = lambda r: sort_key(r, criterion)
    return {"profile": profile, "criterion": criterion, "lang": lang, "excluded": sorted(excluded, key=lambda x: x["name"]),
            "eligible": sorted((r for r in routes if r["verdict"] == "eligible"), key=key),
            "to_confirm": sorted((r for r in routes if r["verdict"] != "eligible"), key=key)}


def checklist(route):
    """Documents to prepare for a route, once each, official ones first."""
    order = {"official": 0, "partner_or_secondary": 1, "typical": 2}
    return sorted(route["doc_items"], key=lambda d: (order.get(d["confidence"], 3), d["label"]))


def doc_tag(d, lang="fr"):
    return pick(DOC_TAG[d["confidence"]], lang)


def doc_label(d, lang="fr"):
    return d["label_fr"] if lang == "fr" else d["label"]


def email_draft(goal, result, route, lang=None):
    """Plain-text note for the user's own address: the goal, the route and the documents to gather. Never sent to a third party,
    and it carries no identity data."""
    lang = lang or result.get("lang", "fr")
    cost, need = fmt(goal.get("cost_mdh") or 0, lang), fmt(goal.get("need_mdh") or 0, lang)
    if lang == "fr":
        head = [f"Objectif : {GOALS_FR[goal.get('goal')]}", f"Coût du projet : {cost} MDH ; montant à financer : {need} MDH",
                f"Tri : {CRITERIA_FR[result['criterion']]}", "", f"Piste : {route['name']}"]
        tail = ["", "Coût : " + route["cost"], "Délai : " + route["time"], "", "Documents à réunir :"]
        end = ["", "FundPilot s'appuie sur une base de connaissances datée, qui peut ne plus être à jour. Confirmez les conditions auprès de "
                   "l'organisme avant de vous y fier. Ce message a été préparé pour vous seul(e)."]
        subject = f"FundPilot : votre piste de financement ({route['name']})"
    else:
        head = [f"Goal: {GOALS[goal.get('goal')]}", f"Project cost: {cost} MDH; amount needed: {need} MDH",
                f"Sorted by: {CRITERIA[result['criterion']]}", "", f"Route: {route['name']}"]
        tail = ["", "How much it costs: " + route["cost"], "How long: " + route["time"], "", "Documents to gather:"]
        end = ["", "FundPilot works from its knowledge base, which is dated and may be out of date. Confirm the terms with the operator "
                   "before you rely on them. This note was prepared for you only."]
        subject = f"FundPilot: funding route for your goal ({route['name']})"
    lines = head + ["- " + x for x in route["reasons"]] + tail
    lines += [f"- {doc_label(d, lang)} ({doc_tag(d, lang)})" for d in checklist(route)]
    return subject, "\n".join(lines + end)


# ---- the wizard: which question to ask next ---------------------------------------------------------------------------------
# Answers that change a figure or a benefit (not whether you qualify): asked after every question the rules are waiting for.
BENEFIT_FIELDS = {"charte_tpme": ["province"], "intelaka": ["sex", "residence_abroad"], "damane_express": ["sex"],
                  "tech_start": ["has_patent"]}
ASK_FIRST = ["sector", "age", "sex", "province", "annual_turnover_mdh", "company_age_years"]      # tie-break order, most basic first


def next_question(goal, base_profile, skipped=(), askable=None, kb=None, today=None):
    """The profile field whose answer would settle the most programmes still in play -> (field, n programmes it affects), or None.
    Only fields the rules engine is waiting for are asked (derived fields are expanded), never one already answered or skipped."""
    keep, _ = candidates(goal, base_profile, kb, today)
    profile = build_profile(goal, base_profile)
    order = {f: i for i, f in enumerate(ASK_FIRST)}

    def pick_one(counts):
        f = sorted(counts, key=lambda k: (-counts[k], order.get(k, len(order)), k))[0]
        return f, counts[f]

    counts = {}
    for r in keep.values():
        for f in {n for x in r["unknown"] for n in x.get("needs", [])}:
            if f in skipped or (askable is not None and f not in askable):
                continue
            counts[f] = counts.get(f, 0) + 1
    if counts:
        return pick_one(counts)
    for pid in keep:                                                  # nothing is blocking: now the answers that sharpen the figures
        for f in BENEFIT_FIELDS.get(pid, []):
            if profile.get(f) is None and f not in skipped and (askable is None or f in askable):
                counts[f] = counts.get(f, 0) + 1
    return pick_one(counts) if counts else None
