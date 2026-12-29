"""Build chunks.jsonl for retrieval: one chunk per program section, with metadata and sources."""
import json, os
from eligibility import load_kb, HERE
import documents
def documents_text(p):
    """Documents of a program by confidence level (official / reported / standard), forms, and what to ask the operator."""
    ar, groups = p["application_requirements"], {"official": [], "partner_or_secondary": [], "typical": []}
    for d in documents.resolve(p):
        groups[d["confidence"]].append(d)
    line = lambda d: f'- {d["label"]} ({d["label_fr"]})' + ("" if d["required"] in (None, True) else " [optional]")
    t = [f'Funding type: {p["funding_type"].replace("_", " ")}. Documents status: {ar["documents_status"].replace("_", " ")}.']
    if groups["official"]:
        t += ["Documents published by the operator or the State:"] + [line(d) for d in groups["official"]]
    if groups["partner_or_secondary"]:
        t += ["Documents reported by banks, partners or the press (not an official list):"] + [line(d) for d in groups["partner_or_secondary"]]
    if groups["typical"]:
        t += ["Standard documents usually asked for this kind of funding (not confirmed for this program):"] + [line(d) for d in groups["typical"]]
    if ar.get("forms"):
        t += ["Forms: " + "; ".join(f["name_fr"] for f in ar["forms"])]
    t.append("Where to apply: " + ar["channel_type"].replace("_", " ") + ".")
    if ar["ask_operator"]:
        t.append("Questions to ask the operator: " + "; ".join(ar["ask_operator"]))
    return "\n".join(t)


def main():
    kb = load_kb(); S = {s["id"]: s for s in kb["sources"]}; out = []
    def add(p, section, body):
        srcs = [{"id": x["source_id"], "title": S[x["source_id"]]["title"], "url": S[x["source_id"]]["url"],
                 "date": S[x["source_id"]]["date"], "reliability": S[x["source_id"]]["reliability"], "supports": x["supports"]} for x in p["sources"]]
        out.append({"chunk_id": f'{p["id"]}::{section}', "program_id": p["id"], "section": section, "tier": p["tier"],
            "instrument": p["instrument"], "applicant_types": p["applicant_types"], "sectors_included": p["sectors_included"],
            "sectors_excluded": p["sectors_excluded"], "regions": p["regions"],
            "funding_min_mdh": p["funding_min_mdh"], "funding_max_mdh": p["funding_max_mdh"],
            "last_checked": p["last_checked"], "verification": p["verification"]["status"], "sources": srcs,
            "text": f'{p["name"]} ({p["institution"]}) - {section}\n{body}'})
    for p in kb["programs"]:
        add(p, "overview", p["summary"] + f' Instrument: {p["instrument"]}. Name in French: {p["name_fr"]}.')
        add(p, "terms", "\n".join(p["terms"]))
        rules = "\n".join(f'- {"REQUIRED" if r["hard"] else "PREFERRED"}: {r["text"]}' + (f' (to check: {r["needs_check"]})' if r.get("needs_check") else "") for r in p["eligibility_rules"])
        mods = "\n".join(f'- {m["text"]}' for m in p["benefit_modifiers"])
        add(p, "eligibility", rules + ("\nBenefits that change with the profile:\n" + mods if mods else ""))
        add(p, "documents", documents_text(p))
        c, dl = p["contact"], p["deadline"]
        add(p, "how_to_apply", p["how_to_apply"] + (f'\nWhere to file: {p["ou_deposer"]["en"]}.' if p["ou_deposer"] else "") + f'\nDeadline: {dl["type"]}' + (f' ({dl["date"]})' if dl["date"] else "") + f'. {dl["note"]}\nWebsite: {c["website"]}. Phone: {c["phone"] or "not found"}.' + (f' Address: {c["address"]}.' if c.get("address") else "") + f' Submission: {c["submission_channel"]}' + (f' Email: {c["email"]}.' if c.get("email") else ""))
        v = p["verification"]
        cav = [f'Verification status: {v["status"].replace("_", " ")}. {v["notes"]}'] + [f"Source conflict: {x}" for x in p["conflicts"]] + [f"To verify: {x}" for x in p["to_verify"]]
        add(p, "caveats", "\n".join(cav))
    path = os.path.join(HERE, "chunks.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for c in out: f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(len(out), "chunks ->", path)
if __name__ == "__main__": main()