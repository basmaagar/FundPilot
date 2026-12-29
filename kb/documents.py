"""The documents of one programme for one applicant.

The programme's own list comes first, each document tagged with how sure we are:
    official               published by the operator or the State
    partner_or_secondary   from a bank brochure, a partner page or the press
    typical                the usual document, not confirmed for this programme
When the programme's list is not officially published (documents_status other than 'published'), the standard 'most
demanded' documents of its funding family (standard_documents.json) are added as 'typical', except those that make no sense
for a business that does not exist yet."""
import json
from pathlib import Path

CONFIDENCE_ORDER = {"official": 0, "partner_or_secondary": 1, "typical": 2}
CONFIDENCE_LABEL = {"official": "official", "partner_or_secondary": "reported (bank, partner or press)",
                    "typical": "standard list: not confirmed by the operator"}
GROUP_OF_STATUS = {"auto_entrepreneur": "auto_entrepreneur", "sarl": "company", "sa": "company", "none_yet": "company", "personne_physique": "personne_physique",
                   "cooperative": "cooperative", "association": "association"}

_CAT = None


def catalogue():
    global _CAT
    if _CAT is None:
        raw = json.loads((Path(__file__).parent / "standard_documents.json").read_text(encoding="utf-8"))
        _CAT = {**raw, "by_id": {d["id"]: d for d in raw["documents"]}}
    return _CAT


def applicant_group(legal_status):
    """'company', 'auto_entrepreneur', 'personne_physique', 'cooperative', 'association', or None (unknown: nothing is filtered out)."""
    return GROUP_OF_STATUS.get(legal_status)


def applies(applies_to, group):
    return group is None or "all" in applies_to or group in applies_to


def resolve(program, profile=None):
    """-> list of {id, label, label_fr, required, confidence, source, made_by, origin}, programme documents first."""
    profile = profile or {}
    ar = program["application_requirements"]
    group = applicant_group(profile.get("legal_status"))
    age = profile.get("company_age_years")
    exists = profile.get("legal_status") != "none_yet" and (age is None or age > 0)      # a business that already operates
    out = []
    for d in ar["documents"]:
        if applies(d.get("applies_to", ["all"]), group):
            out.append({"id": d["id"], "label": d["label"], "label_fr": d.get("label_fr", d["label"]), "required": d.get("required"),
                        "confidence": d.get("confidence", "official"), "source": d.get("source"),
                        "made_by": d.get("made_by", "applicant"), "origin": "program"})
    if ar["documents_status"] != "published":
        cat = catalogue()
        have = {d["id"] for d in out}
        family = cat["families"][cat["funding_family"][program["funding_type"]]]
        for s in family["documents"]:
            c = cat["by_id"][s["id"]]
            if s["id"] in have or not applies(s.get("applies_to", c["applies_to"]), group):
                continue
            if c.get("needs_activity") and not exists:
                continue
            out.append({"id": c["id"], "label": c["label"], "label_fr": c["label_fr"], "required": s.get("required"),
                        "confidence": "typical", "source": None, "made_by": c["made_by"], "origin": "standard"})
    return out


def summary(docs):
    n = {k: 0 for k in CONFIDENCE_ORDER}
    for d in docs:
        n[d["confidence"]] += 1
    return n