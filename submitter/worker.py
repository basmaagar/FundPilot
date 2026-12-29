"""The process started by job.start(): python -m submitter.worker. It reads its job on stdin and writes its state on stdout. See job.py."""
import base64
import json
import os
import queue
import sys
import threading
import traceback

from .agent import run_agent
from .browser import DomaineBloque, Portal
from . import needs as N
from .facts import build_facts
from .policy import FailoverPolicy, GeminiPolicy, rule_policy
from .run import PROGRAM_TEXT

WAIT_S = 20 * 60


def main(given, out):
    """`given`: binary stream of JSON lines (the job, then the answers). `out`: binary stream that receives the state after each step."""
    job = json.loads(given.readline())
    answers, listening, closed = queue.Queue(), [], []
    st = {"events": [], "pending": None, "result": None, "alive": True}

    def save():
        out.write(json.dumps(st, ensure_ascii=False).encode() + b"\n")
        out.flush()

    def listen():
        for line in given:
            answers.put(json.loads(line)["value"])
        closed.append(True)
        answers.put(None)                                    # the page's process is gone: no answer will come

    def wait_answer(pending):
        if not listening:                                    # from the first question on, not before: the browser has started by then
            listening.append(threading.Thread(target=listen, daemon=True))
            listening[0].start()
        while not answers.empty() and not closed:            # a second click on the previous question is not an answer to this one
            answers.get_nowait()
        st["pending"] = pending
        save()
        try:
            v = None if closed else answers.get(timeout=WAIT_S)
        except queue.Empty:
            v = None
        st["pending"] = None
        save()
        return v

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

    files = {doc: (name, base64.b64decode(data)) for doc, (name, data) in job.pop("files").items()}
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
    if isinstance(pol, GeminiPolicy):                        # always: a suspected injection leaves the run to the rules
        def switched(why):
            st["policy"], st["fallback_reason"] = "rules", why
            save()
        pol = FailoverPolicy(pol, rule_policy(facts, job["program"], interactive), on_switch=switched)
    st["policy"] = "gemini" if isinstance(getattr(pol, "primary", pol), GeminiPolicy) else "rules"
    save()
    try:
        with Portal(job["url"], headed=os.environ.get("FUNDPILOT_HEADLESS") != "1", approve=approve) as portal:
            res = run_agent(pol, portal, facts, ask=ask if interactive else None, human=human, on_event=on_event, program=job["program"])
        res.pop("events", None)
        res.pop("trace", None)
        res["model_calls"] = getattr(pol, "calls", 0)
        if res["plafond"]:
            res["status"] = "stopped"                        # the word the page knows; the summary says which limit
        st["result"] = res
    except DomaineBloque as e:
        st["result"] = {"status": "refused", "summary": f"Rien n'a été envoyé : {e}. Les adresses permises se règlent avec FUNDPILOT_HOTES_AUTORISES."}
    except Exception as e:
        st["result"] = {"status": "error", "summary": f"{type(e).__name__}: {e}"}
        traceback.print_exc()
    st["pending"], st["alive"] = None, False
    save()


if __name__ == "__main__":
    pipe = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)                                            # anything printed goes to the log, never among the states
    try:
        main(sys.stdin.buffer, pipe)
    except Exception:
        traceback.print_exc()
    sys.stderr.flush()
    os._exit(0)                                              # do not wait for the thread that listens to stdin
