"""Validate programs.json: structure, source ids, rule fields/operators, dates, verification status."""
import json, os, re, sys
from eligibility import load_kb, leaves, OPS, HERE
from financement import TYPES
FIELDS = {"annual_turnover_mdh","company_age_years","sector","amount_needed_mdh","project_cost_mdh","own_contribution_pct",
 "jobs_per_mdh","planned_stable_jobs","age","sex","woman_manager","women_majority_capital","residence_abroad","returned_resident",
 "has_received_public_support","employment_status","priority_groups","is_innovative_startup","stage","has_patent",
 "legal_status","purpose","employees","cnss_registered","company_creation_year","province","province_category",
 "large_company_capital_pct","has_public_shareholder","debt_ratio","turnover_band","is_industry","is_company"}
REQ = ["id","tier","name","institution","instrument","applicant_types","summary","terms","eligibility_rules","required_documents",
       "how_to_apply","deadline","contact","sources","conflicts","to_verify","last_checked","verification","application_requirements","funding_type"]
CHANNELS = {"partner_bank", "operator", "accredited_structure", "public_agency", "local_authority"}
VSTATUS = {"verified_official", "partly_verified", "unconfirmed_on_operator_page"}
RELIAB = {"official_operator", "official_legal", "official_government_portal", "official_regional", "official_regional_outdated", "press", "partner_bank_brochure", "international_institution", "unofficial_guide"}
ISO = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
def main():
    kb = load_kb(); errs = []
    global CAT, SRC
    CAT = json.load(open(os.path.join(HERE, "standard_documents.json"), encoding="utf-8")); CAT["by_id"] = {d["id"]: d for d in CAT["documents"]}
    SRC = {s["id"]: s for s in kb["sources"]}
    sids = {s["id"] for s in kb["sources"]}
    for s in kb["sources"]:
        if not ISO.match(s["date"]): errs.append(f'source {s["id"]}: bad date')
        if s["reliability"] not in RELIAB: errs.append(f'source {s["id"]}: unknown reliability {s["reliability"]}')
    ids = set()
    for p in kb["programs"]:
        pid = p.get("id", "?")
        if pid in ids: errs.append(f"duplicate id {pid}")
        ids.add(pid)
        for k in REQ:
            if k not in p: errs.append(f"{pid}: missing {k}")
        if not p.get("sources"): errs.append(f"{pid}: no sources")
        for s in p.get("sources", []):
            if s["source_id"] not in sids: errs.append(f"{pid}: unknown source {s['source_id']}")
        v = p.get("verification", {})
        if v.get("status") not in VSTATUS: errs.append(f"{pid}: bad verification status")
        for s in v.get("official_sources", []):
            if s not in sids: errs.append(f"{pid}: verification cites unknown source {s}")
        if v.get("status") == "verified_official":
            if not any(kb_s["reliability"].startswith("official") and kb_s["id"] in v.get("official_sources", []) for kb_s in kb["sources"]):
                errs.append(f"{pid}: verified_official needs an official source")
        rids = set()
        def chk(c, where):
            if c["op"] not in OPS: errs.append(f"{where}: bad op {c['op']}")
            if c["field"] not in FIELDS: errs.append(f"{where}: unknown field {c['field']}")
        for r in p.get("eligibility_rules", []):
            if r["id"] in rids: errs.append(f"{pid}: duplicate rule {r['id']}")
            rids.add(r["id"])
            if r["source"] not in sids: errs.append(f"{pid}.{r['id']}: unknown source")
            if r.get("if_missing", "note") != "note": errs.append(f"{pid}.{r['id']}: bad if_missing")
            for c in leaves(r): chk(c, f"{pid}.{r['id']}")
        for m in p.get("benefit_modifiers", []):
            if m["source"] not in sids: errs.append(f"{pid}.modifier: unknown source")
            for c in leaves(m["if"]): chk(c, f"{pid}.modifier")
        if not ISO.match(p.get("last_checked", "")): errs.append(f"{pid}: bad last_checked")
        if "response_delay_days" in p:
            d = p["response_delay_days"]
            if type(d) is not int or d < 1: errs.append(f"{pid}: response_delay_days must be a positive whole number of days")
            if p.get("response_delay_source") not in sids: errs.append(f"{pid}: response_delay_days needs a known response_delay_source")
        w = p.get("delai")
        if w is not None:
            if w.get("source") not in sids: errs.append(f"{pid}: delai needs a known source")
            if not all((w.get("detail") or {}).get(x) for x in ("fr", "en")): errs.append(f"{pid}: delai needs its detail in both languages")
            if w.get("days") is not None and (type(w["days"]) is not int or w["days"] < 1 or not all((w.get("quoi") or {}).get(x) for x in ("fr", "en"))):
                errs.append(f"{pid}: delai.days must be whole days, with `quoi` saying what they measure")
        told = (w["days"], w["source"]) if w and w.get("au_demandeur") else (None, None)      # le suivi lit response_delay_* : la même donnée, ou rien
        if told != (p.get("response_delay_days"), p.get("response_delay_source")): errs.append(f"{pid}: response_delay_* must repeat the delai given to the applicant, and nothing else")
        for k in ("type_principal", "type_secondaire"):
            if k not in p: errs.append(f"{pid}: missing {k} (null when no source settles it)")
            elif p[k] is not None and p[k] not in TYPES: errs.append(f"{pid}: bad {k} {p[k]}")
        if p.get("type_secondaire") and (not p.get("type_principal") or p["type_secondaire"] == p["type_principal"]): errs.append(f"{pid}: type_secondaire needs a different type_principal")
        if not (SRC.get(p.get("type_source")) or {"reliability": ""})["reliability"].startswith("official") or not ISO.match(p.get("type_checked_on") or ""):
            errs.append(f"{pid}: the funding type needs an official type_source and its type_checked_on date")
        if p.get("type_principal") is None and not p.get("type_note"): errs.append(f"{pid}: a null type_principal needs a type_note")
        lo, hi = p.get("duree_min_mois", "?"), p.get("duree_max_mois", "?")
        if any(x is not None and (type(x) is not int or x < 1) for x in (lo, hi)): errs.append(f"{pid}: duree_min_mois and duree_max_mois must be whole months or null")
        elif lo is not None and hi is not None and lo > hi: errs.append(f"{pid}: duree_min_mois is above duree_max_mois")
        if (lo, hi) != (None, None) and (not (SRC.get(p.get("duree_source")) or {"reliability": ""})["reliability"].startswith("official") or not ISO.match(p.get("duree_checked_on") or "")):
            errs.append(f"{pid}: a duration needs an official duree_source and its duree_checked_on date")
        if "ou_deposer" not in p: errs.append(f"{pid}: missing ou_deposer (null when no source says where to apply)")
        elif p["ou_deposer"] is not None:
            w = p["ou_deposer"]
            if not (w.get("fr") and w.get("en")) or not ISO.match(w.get("checked_on") or "") or not (SRC.get(w.get("source")) or {"reliability": ""})["reliability"].startswith("official"):
                errs.append(f"{pid}: ou_deposer needs fr, en, checked_on and an official source")
        c = p["contact"]
        if c.get("email"):
            src = next((x for x in kb["sources"] if x["id"] == c.get("email_source")), None)
            if not src or not src["reliability"].startswith("official"):
                errs.append(f"{pid}: email needs an email_source that is an official source")
        ar = p.get("application_requirements", {})
        if ar.get("channel_type") not in CHANNELS: errs.append(f"{pid}: bad channel_type")
        if p.get("funding_type") not in CAT["funding_family"]: errs.append(f"{pid}: bad funding_type {p.get('funding_type')}")
        st = ar.get("documents_status")
        if st not in ("published", "partly_published", "unpublished"): errs.append(f"{pid}: bad documents_status")
        seen, conf = set(), []
        for d in ar.get("documents", []):
            did = d.get("id")
            if did not in CAT["by_id"]: errs.append(f"{pid}: document {did} is not in standard_documents.json")
            if did in seen: errs.append(f"{pid}: duplicate document {did}")
            seen.add(did)
            c = d.get("confidence"); conf.append(c)
            if c not in ("official", "partner_or_secondary", "typical"): errs.append(f"{pid}.{did}: bad confidence {c}"); continue
            if c == "typical" and d.get("source"): errs.append(f"{pid}.{did}: a typical document must not cite a source")
            if c != "typical":
                src = SRC.get(d.get("source"))
                if not src: errs.append(f"{pid}.{did}: {c} document needs a known source")
                elif c == "official" and not src["reliability"].startswith("official"): errs.append(f"{pid}.{did}: official document cites a non-official source")
            if d.get("made_by") not in CAT["made_by"]: errs.append(f"{pid}.{did}: bad made_by")
            if not set(d.get("applies_to", [])) <= set(CAT["applicant_groups"]) or not d.get("applies_to"): errs.append(f"{pid}.{did}: bad applies_to")
        if st == "published" and "official" not in conf: errs.append(f"{pid}: published but no official document")
        if st == "unpublished" and "official" in conf: errs.append(f"{pid}: unpublished but has official documents")
        if not ar.get("documents"): errs.append(f"{pid}: no documents at all (the standard list is added at run time, but research must record what was found)")
        for f_ in ar.get("extra_fields", []):
            if f_ not in FIELDS: errs.append(f"{pid}: extra_fields has unknown field {f_}")
        if not isinstance(ar.get("ask_operator"), list): errs.append(f"{pid}: ask_operator must be a list")
    for v in kb.get("autres_voies", []):
        if not all(v[k].get(x) for k in ("title", "text") for x in ("fr", "en")) or not v.get("sources"): errs.append(f"autres_voies.{v.get('id')}: needs titles, texts and sources")
        for s in v.get("sources", []):
            if not (SRC.get(s) or {"reliability": ""})["reliability"].startswith("official"): errs.append(f"autres_voies.{v['id']}: {s} is not a known official source")
    print(f'{len(kb["programs"])} programs, {len(sids)} sources, {len(errs)} problems')
    for e in errs: print(" -", e)
    sys.exit(1 if errs else 0)
if __name__ == "__main__": main()