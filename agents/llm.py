"""The only place the agents talk to a language model. Every call can fail or be absent: callers always
have a deterministic fallback, and no LLM output is used without validation."""
import json
import threading
import time

from audit import ErreurJournal, Journal, nouvel_id
from rag import gemini

_journal, _id, _verrou = None, nouvel_id("assistant"), threading.Lock()


def _noter(resultat, modele, **detail):
    """The chat's model calls go to the audit log under a random pseudonym of this process: model, duration, estimated tokens, never the content."""
    global _journal
    with _verrou:
        if _journal is None:
            _journal = Journal(_id)
    _journal.ajouter("appel_modele", "modele", modele, resultat, **detail)


def tracer(modele, appel, repli=lambda: None, taille=0):
    """appel(), written down before it leaves and after it returns. When the log cannot be written nothing leaves: repli() answers instead."""
    try:
        _noter("engage", modele)
    except ErreurJournal:
        return repli()
    t0, out, ok = time.monotonic(), None, False
    try:
        out = appel()
        ok = True
        return out
    finally:
        try:
            _noter("ok" if ok else "echec", modele, duree_ms=round((time.monotonic() - t0) * 1000), jetons=(taille + len(str(out or ""))) // 4, estime=True)
        except ErreurJournal:
            pass                                             # the call is done and announced; the next one will not leave


def _generer(prompt, **kw):
    def sans_trace():
        raise gemini.GeminiError("audit log not available")
    return tracer(kw["model"], lambda: gemini.generate(prompt, **kw), sans_trace, len(prompt) + len(kw.get("system") or ""))


class LLM:
    """extract(prompt, system) -> dict or None (JSON mode, small model); write(prompt, system) -> str or None."""

    def extract(self, prompt, system=""):
        return None

    def write(self, prompt, system=""):
        return None

    def extract_many(self, prompt, system=""):
        """Like extract, for a longer JSON answer (several texts at once). Same fallback: None."""
        return self.extract(prompt, system)

    @property
    def available(self):
        return False


class GeminiLLM(LLM):
    def __init__(self, key=None, model=None, fast_model=None):
        self.key = gemini.api_key(key)
        self.model, self.fast_model = model or gemini.MODEL, fast_model or gemini.FAST_MODEL
        self.errors = []

    @property
    def available(self):
        return bool(self.key)

    def extract(self, prompt, system=""):
        if not self.key:
            return None
        try:
            out = json.loads(_generer(prompt, system=system, model=self.fast_model, json_mode=True,
                                      key=self.key, max_tokens=800, temperature=0))
            return out if isinstance(out, dict) else None
        except (gemini.GeminiError, ValueError) as e:
            self.errors.append(str(e)[:120])
            return None

    def extract_many(self, prompt, system=""):
        """One JSON answer holding several texts: the main model, room for a few paragraphs."""
        if not self.key:
            return None
        try:
            out = json.loads(_generer(prompt, system=system, model=self.model, json_mode=True,
                                      key=self.key, max_tokens=4096, temperature=0.2))
            return out if isinstance(out, dict) else None
        except (gemini.GeminiError, ValueError) as e:
            self.errors.append(str(e)[:120])
            return None

    def write(self, prompt, system=""):
        if not self.key:
            return None
        try:
            return _generer(prompt, system=system, model=self.model, key=self.key, max_tokens=900, temperature=0.2).strip()
        except gemini.GeminiError as e:
            self.errors.append(str(e)[:120])
            return None