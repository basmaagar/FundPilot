"""A small façade over the compiled graph: start a session, send a message, read the state.

    a = Assistant(Deps(kb=..., retriever=..., llm=GeminiLLM(key)))
    new = a.start("session-1", identity={"verified": True, "data": {...}})
    new = a.send("session-1", "I run an SARL ...")      # -> the new messages (dicts with role/text/kind/data)

Sessions are checkpointed in memory; set FUNDPILOT_PERSIST_SESSIONS=1 to keep them on disk (they contain identity data).
Assistant.backend tells whether the real LangGraph or the built-in engine (agents/engine.py) runs the graph."""
import os

from . import schema
from .graph import Deps, build_graph
from .lg import BACKEND, Command, InMemorySaver, file_checkpointer
from .pack import pack_markdown


def default_checkpointer():
    """Sessions live in memory (gone when the app stops) unless FUNDPILOT_PERSIST_SESSIONS=1: the saved state contains the
    identity data and the packs, so keeping it on disk is an explicit choice."""
    if os.environ.get("FUNDPILOT_PERSIST_SESSIONS") == "1":
        return file_checkpointer() or InMemorySaver()
    return InMemorySaver()


class Assistant:
    def __init__(self, deps: Deps, checkpointer=None):
        self.deps = deps
        self.backend = BACKEND
        self.saver = checkpointer or default_checkpointer()
        self.graph = build_graph(deps).compile(checkpointer=self.saver)

    @staticmethod
    def _cfg(thread):
        return {"configurable": {"thread_id": thread}, "recursion_limit": 80}

    def state(self, thread):
        snap = self.graph.get_state(self._cfg(thread))
        return dict(snap.values) if snap and snap.values else {}

    def started(self, thread):
        return bool(self.state(thread))

    def _run(self, thread, payload):
        before = len(self.state(thread).get("log", []))
        self.graph.invoke(payload, self._cfg(thread))
        return self.state(thread).get("log", [])[before:]

    def start(self, thread, identity=None, profile=None):
        """Start a session (no-op if the thread already exists). Returns the first messages."""
        if self.started(thread):
            return []
        return self._run(thread, {"identity": identity or {}, "profile": profile or {}, "thread": thread})

    def send(self, thread, text):
        return self._run(thread, Command(resume=text))

    def set_identity(self, thread, identity):
        """Give the session a (newly) verified identity. If it was waiting for that, the next message resumes the packs."""
        self.graph.update_state(self._cfg(thread), {"identity": identity})

    def set_profile(self, thread, updates):
        """Apply form edits (validated) and ask the graph to refresh the ranking. -> (new messages, rejected)."""
        ok, bad = schema.coerce_many(updates)
        st = self.state(thread)
        profile = dict(st.get("profile", {}))
        profile.update(ok)
        self.graph.update_state(self._cfg(thread), {"profile": profile})
        return self.send(thread, "/refresh"), bad

    def pack_markdown(self, thread, program_id):
        pack = self.state(thread).get("packs", {}).get(program_id)
        return pack_markdown(pack) if pack else None

    def set_dossier_files(self, thread, program_id, files):
        """Keep the Word files built for a program (memory only) so that a delivery can include them."""
        self.deps.dossiers.setdefault(thread, {})[program_id] = dict(files)

    def dossier_files(self, thread, program_id=None):
        d = self.deps.dossiers.get(thread, {})
        return d.get(program_id, {}) if program_id else d

    def deliveries(self, thread):
        """Public status (no personal data) of every delivery requested in this session."""
        d = self.deps.delivery
        if d is None:
            return []
        return [s for s in (d.status(r) for r in self.state(thread).get("deliveries", [])) if s]

    def delete(self, thread):
        """Forget a session completely (state, identity data, packs)."""
        self.deps.dossiers.pop(thread, None)
        fn = getattr(self.saver, "delete_thread", None)
        if fn:
            fn(thread)