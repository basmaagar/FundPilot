"""Run the submission agent as a separate process that the page can follow and answer.

Why a process: the agent drives a visible browser window and waits for the person (approval, the robot check), while the page keeps
answering. The two talk through the process's own pipes, one JSON line per message, so that no personal data is ever written on disk (the
job holds the identity, the answers and the supporting documents). The steps are read from the audit log (audit/), which holds none of it:

    stdin   first line: what to do (identity, profile, project answers, documents); then one line per answer to a pending question
    stdout  the state after each step: the question it is waiting on (if any), the result when done
    stderr  the technical log, of which only the end is kept, in memory

start() returns the job's name as a Path (nothing exists there); clean() stops the process and forgets everything. If the page's
process ends, the pipes close and the agent stops waiting: nothing is submitted without an approval."""
import base64
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
from pathlib import Path

from audit import ErreurJournal, Journal, lecture, nouvel_id

ROOT = Path(__file__).resolve().parent.parent
LOG_BYTES = 6000
_JOBS = {}
_SESSION = nouvel_id("session")                       # a random pseudonym for this run of the application, linked to nobody


class _Job:
    def __init__(self, proc, depot):
        self.depot = depot
        self.proc, self.log, self.write = proc, b"", threading.Lock()
        self.fin = threading.Lock()                          # two clicks on « Arrêter »: one stop, one line in the log
        self.state = {"events": [], "pending": None, "result": None, "alive": True}
        self.read = [threading.Thread(target=f, daemon=True) for f in (self._states, self._errors)]
        for t in self.read:
            t.start()

    def _states(self):
        for line in self.proc.stdout:
            try:
                self.state = json.loads(line)
            except ValueError:
                pass
        if not self.state.get("result"):                     # the process ended without a word
            self.state = {**self.state, "pending": None, "alive": False}

    def _errors(self):
        for line in self.proc.stderr:
            self.log = (self.log + line)[-LOG_BYTES:]

    def send(self, message):
        with self.write:
            self.proc.stdin.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
            self.proc.stdin.flush()


def start(url, program, policy, identity, profile, record, files, *, key=None, answers=None, consent=False, interactive=False):
    """files: {document id: (file name, bytes)} -> the job (a Path used as a name).
    policy: "auto" (Gemini when a key is available, else the rules), "gemini" or "rules".
    answers/consent: what was asked before the launch (submitter.needs); interactive: let the run ask questions (the command line does; the page does not)."""
    d = Path("fundpilot_job_" + secrets.token_hex(8))
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if key:
        env["GEMINI_API_KEY"] = key
    p = subprocess.Popen([sys.executable, "-m", "submitter.worker"], cwd=str(ROOT), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         start_new_session=os.name != "nt")          # its own group: stopping it stops its browser too
    job = _JOBS[str(d)] = _Job(p, nouvel_id("depot"))
    message = {"depot": job.depot, "session": _SESSION, "url": url, "program": program, "policy": policy, "identity": identity, "profile": profile, "record": record,
               "files": {doc: [name, base64.b64encode(data).decode()] for doc, (name, data) in files.items()},
               "answers": answers or {}, "consent": bool(consent), "interactive": bool(interactive)}

    def hand_over():                                         # the process reads it once it has started: do not make the page wait
        try:
            job.send(message)
        except (OSError, ValueError):
            pass                                             # it already ended: its state says so
    threading.Thread(target=hand_over, daemon=True).start()
    return d


def state(d, etapes=True):
    """`etapes`: read the steps in the audit log too (not needed to know whether it runs)."""
    job = _JOBS.get(str(d))
    if job:
        depot, st = getattr(job, "depot", None), job.state
        if not depot or not etapes:
            return st
        try:
            return {**st, "events": lecture.etapes(depot)}
        except ErreurJournal:                                # the agent stops by itself when it cannot write; here there is only nothing to show
            return {**st, "events": []}
    try:                                                     # a folder left by an earlier version is still read, never written
        return json.loads((Path(d) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"events": [], "pending": None, "result": None, "alive": True}


def answer(d, value):
    try:
        _JOBS[str(d)].send({"value": value})
    except (KeyError, OSError, ValueError):
        raise OSError("could not hand the answer to the worker") from None


def stop(d):
    job = _JOBS.get(str(d))
    if job is None or job.proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(job.proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(job.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def arreter(d):
    """The person pressed « Arrêter ». The process and its browser are killed at once, whatever they were doing; then the stop is written in the audit
    log and the state is kept: the steps done are in the log, the answers and documents in the page's session, so that the run can start again.
    -> the result; None when there is no such run. A run that ended by itself in the meantime keeps its own result."""
    job = _JOBS.get(str(d))
    if job is None:
        return None
    with job.fin:
        if job.state.get("result"):
            return job.state["result"]
        stop(d)
        try:
            job.proc.wait(10)
        except subprocess.TimeoutExpired:
            job.proc.kill()
        for t in job.read:
            t.join(5)
        if job.state.get("result"):
            return job.state["result"]
        envoi, etapes, trace = "aucun", 0, True
        try:
            lignes = lecture.evenements(job.depot, type="envoi")
            envoi = "recu" if any(r["resultat"] == "recu" for r in lignes) else "incertain" if lignes else "aucun"      # « engage » is written before the click
            etapes = len(lecture.etapes(job.depot))
            journal = Journal(job.depot, _SESSION)
            try:
                journal.ajouter("arret_utilisateur", "utilisateur", "agent", "arret" if envoi == "aucun" else f"envoi_{envoi}", etapes=etapes)
            finally:
                journal.fermer()
        except ErreurJournal:                                # stopped all the same: what could not be written is said
            trace, envoi = False, envoi if envoi != "aucun" else "inconnu"
        job.state = {**job.state, "pending": None, "alive": False, "result": {"status": "arrete", "envoi": envoi, "etapes": etapes, "trace": trace, "summary": ""}}
        return job.state["result"]


def worker_log(d):
    job = _JOBS.get(str(d))
    return job.log.decode("utf-8", "replace")[-1500:] if job else ""


def clean(d):
    stop(d)
    job = _JOBS.pop(str(d), None)
    if job is None:
        return
    try:
        job.proc.wait(10)
    except subprocess.TimeoutExpired:
        job.proc.kill()
    for t in job.read:
        t.join(2)
    for pipe in (job.proc.stdin, job.proc.stdout, job.proc.stderr):
        try:
            pipe.close()
        except OSError:
            pass
