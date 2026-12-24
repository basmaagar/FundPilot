"""Local list of submissions made through the agent: the proof you can look at later. One JSON line per event, in
data/submissions.jsonl (override with FUNDPILOT_HISTORY). It holds the reference, programme, time, whether the receipt matched,
the document names with fingerprints and the id of the confirmation email. No identity data."""
import json
import os
import time
from pathlib import Path


def _path():
    return Path(os.environ.get("FUNDPILOT_HISTORY", "data/submissions.jsonl"))


def add(reference, program_id, programme, verified, documents, **extra):
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {"reference": reference, "program_id": program_id, "programme": programme, "verified": bool(verified),
           "documents": [{"name": n, "sha256": h} for n, h in documents], "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()), **extra}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def all_records():
    """Latest record per reference, newest first (a later line with the same reference updates the earlier one)."""
    p, out = _path(), {}
    if not p.exists():
        return []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        out[r["reference"]] = {**out.get(r["reference"], {}), **r}
    return sorted(out.values(), key=lambda r: r.get("at", ""), reverse=True)


def has(reference):
    return any(r["reference"] == reference for r in all_records())