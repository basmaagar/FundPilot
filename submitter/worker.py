"""The process started by job.start(): python -m submitter.worker <job folder>. See job.py."""
import json
import os
import sys
import time
import traceback
from pathlib import Path

from .agent import run_agent
from .browser import Portal
from . import needs as N
from .facts import build_facts
from .job import replace_retry
from .policy import FailoverPolicy, GeminiPolicy, rule_policy
from .run import PROGRAM_TEXT

WAIT_S = 20 * 60


def main(folder):
    d = Path(folder)
    job = json.loads((d / "input.json").read_text(encoding="utf-8"))
    st = {"events": [], "pending": None, "result": None, "alive": True}

    def save():
        tmp = d / "state.tmp"
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        replace_retry(tmp, d / "state.json")             # a reader holding the file open must not stop the run (Windows)

    def wait_answer(pending):
        (d / "answer.json").unlink(missing_ok=True)
        st["pending"] = pending
        save()
        t0 = time.time()
        while time.time() - t0 < WAIT_S:
            if (d / "answer.json").exists():
                try:
                    v = json.loads((d / "answer.json").read_text(encoding="utf-8"))["value"]
                except (OSError, ValueError, KeyError):
                    time.sleep(0.2)
                    continue
                (d / "answer.json").unlink(missing_ok=True)
                st["pending"] = None
                save()
                return v
            time.sleep(0.4)
        st["pending"] = None
        save()
        return None

    def ask(question, kind, options, document):
        v = wait_answer({"type": "ask", "kind": kind, "question": question, "options": [o for o in (options or []) if o and not o.strip().startswith(("—", "-"))], "document": document})
        if kind == "confirm":
            return v is True
        return v

    def approve(summary):
        return wait_answer({"type": "approve", "summary": summary}) is True

    def human(reason):
        st["pending"] = {"type": "human", "question": reason}
        save()
        ok = portal.wait_for_human_robot_check()
        st["pending"] = None
        save()
        return ok

    def on_event(e):
        st["events"].append({k: e.get(k) for k in ("i", "tool", "ok", "label", "error", "source", "document", "file", "chars", "kind", "submit")})
        save()

    files = {doc: (name, (d / "files" / name).read_bytes()) for doc, name in job["files"].items()}
    facts = build_facts(job["identity"], job["profile"], job["record"], files)
    facts.add("portail.identifiant", "Adresse e-mail du compte du portail", "demo@guichet-demo.example")
    facts.add("portail.code_acces", "Code d'accès du compte du portail", "000000")
    N.apply(facts, job.get("answers"), job.get("consent"))
    interactive = bool(job.get("interactive"))
    pol = None
    if job["policy"] in ("gemini", "auto"):
        pol = GeminiPolicy(facts, PROGRAM_TEXT.get(job["program"], job["program"]), interactive=interactive)
        if not pol.key:
            if job["policy"] == "gemini":
                st["result"] = {"status": "error", "summary": "No Gemini API key (GEMINI_API_KEY in .env)."}
                st["alive"] = False
                return save()
            pol = None
    if pol is None:
        pol = rule_policy(facts, job["program"], interactive)
    if isinstance(pol, GeminiPolicy) and job["policy"] == "auto":
        def switched(why):
            st["policy"], st["fallback_reason"] = "rules", why
            save()
        pol = FailoverPolicy(pol, rule_policy(facts, job["program"], interactive), on_switch=switched)
    st["policy"] = "gemini" if isinstance(getattr(pol, "primary", pol), GeminiPolicy) else "rules"
    save()
    try:
        with Portal(job["url"], headed=os.environ.get("FUNDPILOT_HEADLESS") != "1", approve=approve) as portal:
            res = run_agent(pol, portal, facts, ask=ask if interactive else None, human=human, max_steps=90, on_event=on_event)
        res.pop("events", None)
        res["model_calls"] = getattr(pol, "calls", 0)
        st["result"] = res
    except Exception as e:
        st["result"] = {"status": "error", "summary": f"{type(e).__name__}: {e}"}
        traceback.print_exc()
    st["pending"], st["alive"] = None, False
    save()


if __name__ == "__main__":
    main(sys.argv[1])
