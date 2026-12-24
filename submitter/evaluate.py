"""Measure the submission agent on many portal variants.

    python -m submitter.evaluate --variants 0-12 --program intelaka --policy rules
    python -m submitter.evaluate --variants 0-3 --program all          # every programme of the portal

Prints, per variant: status, steps, errors recovered, questions asked, and a summary rate. Use --policy gemini (needs GEMINI_API_KEY)
to compare the model with the rule baseline on the same variants. The portal is served from ./portal on a local port."""
import argparse
import functools
import http.server
import json
import threading
from pathlib import Path

from dossier import sample as S
from submitter.run import PROGRAMS, run_submission, sample_files, sample_record

PORTAL = Path(__file__).resolve().parent.parent / "portal"


def parse(r):
    a, _, b = r.partition("-")
    return list(range(int(a), int(b or a) + 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default="0-12")
    ap.add_argument("--program", default="intelaka", choices=PROGRAMS + ["all"])
    ap.add_argument("--policy", default="rules", choices=["rules", "gemini"])
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args()
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(PORTAL))
    h.log_message = lambda *x, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    rows = []
    import os, tempfile
    tmp = tempfile.mkdtemp()
    cin = os.path.join(tmp, "cin_scan.pdf")
    Path(cin).write_bytes(b"%PDF-1.4 sample\n")

    TEXT = [(r"ratio", "2.8"), (r"consulaire", "123456789"), (r"salaire", "4000"), (r"cr[ée]dit", "200000")]

    def ask(q, kind, options, document):
        if kind == "confirm":
            return True
        if kind == "file":
            return cin
        real = [o for o in options if o and not o.lower().startswith(("choisir", "—", "-", "sélection"))]
        if real:
            return real[0]
        import re
        return next((v for rx, v in TEXT if re.search(rx, q.lower())), "inconnu")
    programs = PROGRAMS if a.program == "all" else [a.program]
    for pid in programs:
        for v in parse(a.variants):
            try:
                r = run_submission(f"{base}?variant={v}&captcha=off", S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, sample_record(pid), sample_files(pid),
                                   policy=a.policy, program=pid, headed=a.headed, approve=lambda s: True, ask=ask)
            except Exception as e:
                r = {"status": f"crash: {e}", "steps": 0, "errors": 0, "asked": 0, "verified": False}
            rows.append((pid, v, r))
            print(f"{pid:<22} variant {v:>2}: {r['status']:<14} steps={r.get('steps')} errors={r.get('errors')} asked={r.get('asked')} verified={r.get('verified')}")
    ok = sum(1 for _, _, r in rows if r["status"] == "submitted" and r.get("verified"))
    print(json.dumps({"policy": a.policy, "program": a.program, "runs": len(rows), "success": ok, "rate": round(ok / max(1, len(rows)), 2)}))
    srv.shutdown()


if __name__ == "__main__":
    main()