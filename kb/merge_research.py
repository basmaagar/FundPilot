"""Merge the documents research (kb/research/<program>.json) into programs.json (v0.4), using the canonical vocabulary of
standard_documents.json. Re-runnable: it always starts from the research files and the programs' other data.

    python merge_research.py            # writes programs.json
Mapping: a researched document id -> one or more canonical ids ([] = a channel note, not a document)."""
import glob
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).parent
CONF_RANK = {"official": 3, "partner_or_secondary": 2, "typical": 1}
RELIAB_MAP = {"official_operator": "official_operator", "official_government_portal": "official_government_portal",
              "partner_bank_brochure": "partner_bank_brochure", "press": "press", "other": "unofficial_guide"}
FUNDING_TYPE = {"intelaka": "guaranteed_loan", "damane_express": "guaranteed_loan", "ilayki_invest": "loan", "capaccess": "loan",
                "green_invest": "loan", "start_tpe": "honour_loan", "tech_boost": "honour_loan", "tech_start": "grant",
                "indh_entrepreneurship": "grant", "charte_tpme": "investment_premium", "mdm_invest": "investment_premium", "istitmar_tpe": "investment_premium", "istitmar_pme": "investment_premium",
                "pact_maroc_pme": "subsidy", "tahfiz_anapec": "hiring_incentive"}
M = {}
def m(canon, *ids):
    for i in ids:
        M[i] = canon if isinstance(canon, list) else [canon]
m("cin_copy", "cin_dirigeants", "cin_promoteur", "cin_dirigeant", "cin_associes", "cin_associes_gerants", "cin_porteurs", "cin",
  "pieces_identite", "cin_membres_equipe")
m("cv_promoters", "cv_promoteur", "cv_porteurs", "cv_equipe", "cv_references")
m("diplomas_experience", "justificatif_experience")
m("residence_certificate", "certificat_residence")
m("statuts", "statuts", "statuts_pv", "extrait_statuts")
m("statuts_women_majority", "statuts_justifiant_femme_majorite_ou_gerance")
m("pv_board", "pv_organe_deliberant")
m("rc_extract", "registre_commerce", "registre_commerce_modele_7", "extrait_registre_commerce", "registre_commerce_formule_7")
m("auto_entrepreneur_card", "carte_auto_entrepreneur_patente")
m("legal_file_bundle", "dossier_juridique_complet")
m("legal_tax_supporting", "justificatifs_juridiques_fiscaux")
m("cooperative_documents", "statuts_pv_cooperative")
m("fiscal_identifiers", "identifiant_fiscal", "ice", "ice_if")
m("tax_compliance_certificate", "attestation_fiscale")
m(["tax_compliance_certificate", "cnss_certificate"], "attestation_fiscale_cnss")
m("cnss_certificate", "attestation_cnss")
m("no_incident_certificate", "attestation_absence_incident_tamwilcom", "attestation_tamwilcom_incidents")
m("employee_cnss_proof", "preuve_immatriculation_cnss_salarie", "attestation_cnss_cooperative")
m("financial_statements", "etats_financiers_certifies_3_ans", "etats_financiers_3_ans", "etats_financiers", "bilans_3_derniers")
m("bank_statements", "releves_bancaires_apport", "releves_bancaires_6_mois", "releves_bancaires", "releves_bancaires_engagements")
m("debt_ratio_inputs", "calcul_ratio_endettement")
m("turnover_proof", "justificatif_chiffre_affaires_3_ans")
m("business_plan", "business_plan", "business_plan_startup")
m(["business_plan", "financial_forecasts"], "business_plan_previsionnels")
m(["business_plan", "financing_plan"], "business_plan_plan_financement")
m("financial_forecasts", "comptes_previsionnels", "previsionnels", "budget_previsionnel")
m(["financial_forecasts", "financing_plan"], "previsionnels_plan_financement")
m("financing_plan", "plan_financement")
m("project_sheet", "fiche_projet", "fiche_projet_business_plan", "fiche_renseignements_business_plan")
m("opportunity_note", "note_opportunite")
m("market_study", "etude_marche")
m("feasibility_study", "etude_faisabilite")
m("company_presentation", "presentation_entreprise")
m("project_presentation_traction", "presentation_projet_traction")
m("quotes_proforma", "devis_proforma", "devis_proforma_equipements", "devis_fournisseurs", "devis_ou_proforma", "devis_prestataire",
  "factures_proforma")
m("programme_budget", "budget_programme", "budget_programme_mvp")
m("lease_or_title", "bail_ou_titre_propriete", "titre_propriete_ou_bail", "promesse_bail_ou_compromis")
m("used_equipment_expertise", "expertise_materiel_occasion")
m("customer_contracts_partnerships", "contrats_clients", "promesse_partenariat")
m("esg_note", "note_esg")
m("green_technical_study", "etude_technique_gain_environnemental")
m("poc_proof", "preuve_poc")
m("patent_proof", "preuve_brevet")
m("expenses_proof", "justificatifs_depenses_investissement")
m("credit_request_form", "demande_credit")
m("investment_declaration_form", "formulaire_declaration_investissement")
m("sworn_declaration", "annexe_3_declaration_honneur")
m("tech_start_annex_1", "annexe_1_infos_startup_equipe")
m("tech_start_annex_2", "annexe_2_presentation_projet")
m("tahfiz_protocol", "projet_protocole_tahfiz")
m("idmaj_contract", "contrat_insertion_idmaj")
m("employment_contract", "copie_legalisee_contrat_travail")
m("mre_status_proof", "preuve_statut_mre")
m("return_proof", "preuve_retour_definitif")
m([], "dossier_complet_banque", "dossier_banque_partenaire", "dossier_candidature_sap")       # channel notes, not documents
# a few ids need two documents in one (the statutes are also listed under their research id)
EXTRA_MAP = {("mdm_invest", "statuts"): ["statuts"], ("mdm_invest", "previsionnels"): ["financial_forecasts", "financing_plan"],
             ("ilayki_invest", "previsionnels"): ["financial_forecasts"], ("capaccess", "previsionnels"): ["financial_forecasts"],
             ("green_invest", "bilans_3_derniers"): ["financial_statements", "tax_compliance_certificate", "cnss_certificate"],
             ("capaccess", "attestation_fiscale_cnss"): ["tax_compliance_certificate", "cnss_certificate"],
             ("indh_entrepreneurship", "attestation_cnss_cooperative"): ["employee_cnss_proof"]}
GROUPS = {"all": "all", "sarl": "company", "sa": "company", "company": "company", "auto_entrepreneur": "auto_entrepreneur",
          "cooperative": "cooperative", "association": "association", None: None}


def slug(url):
    u = urlparse(url)
    s = re.sub(r"[^a-z0-9]+", "_", (u.netloc.replace("www.", "") + "_" + u.path.strip("/").split("/")[-1]).lower()).strip("_")
    return ("r_" + s)[:48]


def main():
    kb = json.loads((HERE / "programs.json").read_text(encoding="utf-8"))
    cat = {c["id"]: c for c in json.loads((HERE / "standard_documents.json").read_text(encoding="utf-8"))["documents"]}
    known_urls = {s["url"]: s["id"] for s in kb["sources"]}
    new_sources, unmapped = {}, []

    def source_id(url, info=None):
        if not url:
            return None
        if url in known_urls:
            return known_urls[url]
        sid = slug(url)
        known_urls[url] = sid
        info = info or {}
        new_sources[sid] = {"id": sid, "title": info.get("title") or url, "publisher": info.get("publisher") or urlparse(url).netloc,
                            "url": url, "date": "2026-12-09", "reliability": RELIAB_MAP.get(info.get("reliability"), "unofficial_guide"),
                            "note": "Found during the documents research of 2026-12-09; read through search results or the page itself."}
        return sid

    for p in kb["programs"]:
        f = HERE / "research" / f"{p['id']}.json"
        if not f.exists():
            print("no research for", p["id"])
            continue
        r = json.loads(f.read_text(encoding="utf-8"))
        info = {s["url"]: s for s in r.get("sources", [])}
        docs = {}
        for d in r["documents"]:
            canon = EXTRA_MAP.get((p["id"], d["id"]), M.get(d["id"]))
            if canon is None:
                unmapped.append((p["id"], d["id"]))
                continue
            for cid in canon:
                conf = d["confidence"]
                sid = source_id(d.get("source_url"), info.get(d.get("source_url"))) if conf != "typical" else None
                if conf != "typical" and not sid:
                    conf = "typical"                                   # a claim with no source cannot be 'official' or 'secondary'
                at = [GROUPS.get(d.get("applies_to"), "all")] if d.get("applies_to") else list(cat[cid]["applies_to"])
                new = {"id": cid, "label_fr": cat[cid]["label_fr"], "label": cat[cid]["label"], "required": d.get("required"),
                       "applies_to": sorted(set(at)), "confidence": conf, "source": sid, "source_label": d["name_fr"][:140],
                       "made_by": cat[cid]["made_by"]}
                if d.get("quote"):
                    new["quote"] = d["quote"][:140]
                old = docs.get(cid)
                if old:
                    best = new if CONF_RANK[new["confidence"]] > CONF_RANK[old["confidence"]] else old
                    best["applies_to"] = ["all"] if "all" in (old["applies_to"] + new["applies_to"]) else sorted(set(old["applies_to"]) | set(new["applies_to"]))
                    docs[cid] = best
                else:
                    docs[cid] = new
        ar = p["application_requirements"]
        ar["documents_status"] = r["documents_status"]
        ar["documents"] = list(docs.values())
        ar["forms"] = r.get("forms", [])
        ar["extra_inputs_fr"] = r.get("extra_inputs_fr", [])
        ar["steps_fr"] = r.get("steps_fr", [])
        ar["channel_note"] = r.get("channel", "")
        merged = list(ar.get("ask_operator", []))
        for q in r.get("ask_operator", []):
            if q not in merged:
                merged.append(q)
        ar["ask_operator"] = merged
        ar["documents_research"] = {"checked_on": r["checked_on"], "not_found": r.get("not_found", [])}
        p["funding_type"] = FUNDING_TYPE[p["id"]]
    if unmapped:
        sys.exit(f"unmapped research documents: {unmapped}")
    kb["sources"] += list(new_sources.values())
    kb["version"] = "0.4"
    kb["generated_on"] = "2026-12-09"
    (HERE / "programs.json").write_text(json.dumps(kb, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"programs.json v0.4: {len(kb['programs'])} programs, {len(new_sources)} new sources")


if __name__ == "__main__":
    main()