"""Run the submission agent as a separate process that the Streamlit page can follow and answer.

Why a process: the agent drives a visible browser window and waits for the person (questions, approval, the robot check). A
Streamlit script is re-run on every click, so the agent lives in its own process and talks to the page through three small files in
a private folder:

    input.json    what to do (identity, profile, project answers, which documents; the documents are saved next to it)
    state.json    written by the agent: the steps so far, the question it is waiting on (if any), the result when done
    answer.json   written by the page: the answer to the pending question

The folder is on this computer only and is deleted when the run ends (clean())."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def start(url, program, policy, identity, profile, record, files, *, key=None, answers=None, consent=False, interactive=False):
    """files: {document id: (file name, bytes)} -> the job folder (Path).
    policy: "auto" (Gemini when a key is available, else the rules), "gemini" or "rules".
    answers/consent: what was asked before the launch (submitter.needs); interactive: let the run ask questions (the command line does; the page does not)."""
    d = Path(tempfile.mkdtemp(prefix="fundpilot_job_"))
    (d / "files").mkdir()
    meta = {}
    for doc, (name, data) in files.items():
        (d / "files" / name).write_bytes(data)
        meta[doc] = name
    (d / "input.json").write_text(json.dumps({"url": url, "program": program, "policy": policy, "identity": identity, "profile": profile,
                                              "record": record, "files": meta, "answers": answers or {}, "consent": bool(consent), "interactive": bool(interactive)}, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ)
    if key:
        env["GEMINI_API_KEY"] = key
    log = open(d / "worker.log", "wb")
    p = subprocess.Popen([sys.executable, "-m", "submitter.worker", str(d)], cwd=str(ROOT), env=env, stdout=log, stderr=log)
    (d / "pid").write_text(str(p.pid))
    return d


def replace_retry(src, dst, tries=40):
    """os.replace that waits a moment when the other process has the target open (Windows refuses with 'Access denied')."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return True
        except PermissionError:
            time.sleep(0.05)
    return False


def state(d):
    try:
        return json.loads((Path(d) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"events": [], "pending": None, "result": None, "alive": True}


def answer(d, value):
    tmp = Path(d) / "answer.tmp"
    tmp.write_text(json.dumps({"value": value}, ensure_ascii=False), encoding="utf-8")
    if not replace_retry(tmp, Path(d) / "answer.json"):
        raise OSError("could not hand the answer to the worker")


def stop(d):
    try:
        pid = int((Path(d) / "pid").read_text())
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        else:
            os.kill(pid, 15)
    except Exception:
        pass


def worker_log(d):
    try:
        return (Path(d) / "worker.log").read_text(encoding="utf-8", errors="replace")[-1500:]
    except OSError:
        return ""


def clean(d):
    stop(d)
    time.sleep(0.3)
    shutil.rmtree(d, ignore_errors=True)
