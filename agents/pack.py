"""The application pack for one confirmed program: what FundPilot knows and prepared, and what still has to be asked.
Built only from the KB, the eligibility result and the user's own data. Nothing is invented: when no document list
is officially published the pack lists what banks and partners report plus the standard documents, tagged by confidence, and
the questions to put to the operator."""
from kb import documents as kbdocs
from . import schema

ID_FIELDS = [("last_name", "Last name"), ("first_name", "First name"), ("birth_date", "Birth date"), ("cin_number", "CIN number"),
             ("expiry_date", "CIN expiry"), ("address", "Address")]


def build_pack(program, result, profile, identity, extra_answers=None, doc_status=None):
    ar = program["application_requirements"]
    used = []
    for r in program["eligibility_rules"]:
        for leaf in elig_leaves(r):
            if leaf["field"] not in used:
                used.append(leaf["field"])
    snapshot = {schema.LABEL.get(k, k): profile[k] for k in used if k in profile}
    for k, v in (extra_answers or {}).items():
        snapshot[schema.LABEL.get(k, k)] = v
    data = (identity or {}).get("data", {})
    docs = []
    for d in kbdocs.resolve(program, profile):
        docs.append({"id": d["id"], "label": d["label"], "label_fr": d["label_fr"], "confidence": d["confidence"], "source": d.get("source"),
                     "made_by": d["made_by"], "required": d["required"], "origin": d["origin"],
                     "status": (doc_status or {}).get(d["id"], "to provide")})
    c = program["contact"]
    return {
        "program_id": program["id"], "funding_type": program["funding_type"], "name": program["name"], "institution": program["institution"],
        "verdict": result["verdict"], "verification": program["verification"]["status"],
        "benefits": result["benefits"], "terms": program["terms"],
        "channel_type": ar["channel_type"], "how_to_apply": program["how_to_apply"],
        "deadline": program["deadline"], "contact": {k: c.get(k) for k in ("website", "phone", "email", "address", "submission_channel")},
        "identity": {label: data[k] for k, label in ID_FIELDS if data.get(k)},
        "identity_verified": bool(identity and identity.get("verified")),
        "profile": snapshot,
        "documents_status": ar["documents_status"], "documents": docs,
        "ask_operator": ar["ask_operator"],
        "warnings": list(program["conflicts"]) + (["Not confirmed on the operator's page: check every figure with the operator."]
                                                   if program["verification"]["status"] == "unconfirmed_on_operator_page" else []),
        "sources": [s["source_id"] for s in program["sources"]],
    }


def elig_leaves(rule):
    from kb.eligibility import leaves
    return leaves(rule)


def pack_markdown(pack):
    L = [f"# Application pack: {pack['name']}", "", f"*{pack['institution']}*", ""]
    L.append(f"**Eligibility (rules engine):** {pack['verdict']}  |  **Verification of the program data:** {pack['verification'].replace('_', ' ')}")
    if pack["benefits"]:
        L += ["", "**Benefits that apply to you:**"] + [f"- {b}" for b in pack["benefits"]]
    L += ["", "## Terms"] + [f"- {t}" for t in pack["terms"]]
    L += ["", "## Where and how to apply", pack["how_to_apply"], "",
          f"Deadline: {pack['deadline']['type']}" + (f" ({pack['deadline']['date']})" if pack["deadline"].get("date") else "") + f". {pack['deadline']['note']}"]
    c = pack["contact"]
    L.append("Contact: " + "; ".join(f"{k}: {v}" for k, v in c.items() if v))
    L += ["", "## Your identity data" + ("" if pack["identity_verified"] else " (identity NOT verified: not valid for a file)")]
    L += [f"- {k}: {v}" for k, v in pack["identity"].items()] or ["- (none)"]
    L += ["", "## Your project data used by the rules"] + [f"- {k}: {v}" for k, v in pack["profile"].items()]
    L += ["", "## Documents"]
    if pack["documents_status"] != "published":
        L.append("The operator has not published an official list for this program. The list below mixes documents reported by banks, "
                 "partners or the press with the standard documents usually asked: confirm it with the operator or your bank.")
    for d in pack["documents"]:
        L.append(f"- [{'x' if d['status'] == 'provided' else ' '}] {d['label']} ({d['status']}; {kbdocs.CONFIDENCE_LABEL[d['confidence']]})")
    if pack["ask_operator"]:
        L += ["", "## Questions to ask the operator or bank"] + [f"- {q}" for q in pack["ask_operator"]]
    if pack["warnings"]:
        L += ["", "## Warnings"] + [f"- {w}" for w in pack["warnings"]]
    L += ["", f"Sources (KB ids): {', '.join(pack['sources'])}"]
    return "\n".join(L)