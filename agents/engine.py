"""A tiny stand-in for the part of LangGraph that FundPilot uses, for machines where LangGraph cannot be imported
(for example Windows application control blocking one of its native DLLs: uuid_utils, ormsgpack).

Same vocabulary as LangGraph: StateGraph(State).add_node / add_edge / add_conditional_edges / compile(checkpointer),
START / END, interrupt() inside a node, Command(resume=...), invoke, get_state, update_state. Same semantics for what we
use: a node returns a partial dict that is merged into the state, interrupt() stops the run and the next invoke(Command(resume=x))
runs the same node again with x as the answer. Checkpointers: InMemorySaver and JsonFileSaver (one JSON file).
agents/lg.py picks the real LangGraph when it imports and this engine otherwise; graph.py is the same for both.
"""
import contextvars
import copy
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

START, END = "__start__", "__end__"
MAX_STEPS = 200


class _Stop(Exception):
    """Raised by interrupt() when there is no answer yet."""

    def __init__(self, payload):
        self.payload = payload


_resume = contextvars.ContextVar("fundpilot_resume", default=(False, None))


def interrupt(payload):
    has, value = _resume.get()
    if has:
        _resume.set((False, None))               # a resume value answers exactly one interrupt
        return value
    raise _Stop(payload)


@dataclass
class Command:
    resume: Any = None


@dataclass
class Snapshot:
    values: dict
    next: tuple


class InMemorySaver:
    def __init__(self):
        self._d, self._lock = {}, threading.RLock()

    def load(self, thread):
        with self._lock:
            return copy.deepcopy(self._d.get(thread))

    def save(self, thread, state, nxt):
        with self._lock:
            self._d[thread] = copy.deepcopy({"state": state, "next": nxt})

    def delete_thread(self, thread):
        with self._lock:
            self._d.pop(thread, None)


class JsonFileSaver(InMemorySaver):
    """Same, persisted in one JSON file (written atomically). The state holds personal data: use with care."""

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        if self.path.exists():
            try:
                self._d = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                self._d = {}

    def _flush(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._d), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self, thread, state, nxt):
        with self._lock:
            super().save(thread, state, nxt)
            self._flush()

    def delete_thread(self, thread):
        with self._lock:
            super().delete_thread(thread)
            self._flush()


class StateGraph:
    def __init__(self, state_schema=None):
        self.nodes, self.edges, self.cond = {}, {}, {}

    def add_node(self, name, fn):
        self.nodes[name] = fn

    def add_edge(self, a, b):
        self.edges[a] = b

    def add_conditional_edges(self, src, fn, targets=None):
        self.cond[src] = fn

    def compile(self, checkpointer=None):
        return CompiledGraph(self, checkpointer or InMemorySaver())


class CompiledGraph:
    def __init__(self, graph, saver):
        self.g, self.saver, self._lock = graph, saver, threading.RLock()

    @staticmethod
    def _thread(config):
        return config["configurable"]["thread_id"]

    def _next(self, node, state):
        if node in self.g.cond:
            return self.g.cond[node](state)
        return self.g.edges.get(node, END)

    def _run(self, thread, state, node, resume=(False, None)):
        steps = 0
        while node != END:
            steps += 1
            if steps > MAX_STEPS:
                raise RuntimeError("graph did not settle (loop?)")
            token = _resume.set(resume)
            try:
                update = self.g.nodes[node](state)
            except _Stop:
                self.saver.save(thread, state, node)
                return state
            finally:
                _resume.reset(token)
            resume = (False, None)
            state = {**state, **(update or {})}
            node = self._next(node, state)
            self.saver.save(thread, state, node if node != END else None)
        return state

    def invoke(self, payload, config=None):
        thread = self._thread(config)
        with self._lock:
            saved = self.saver.load(thread)
            if isinstance(payload, Command):
                if not saved or not saved.get("next"):
                    raise RuntimeError("nothing to resume")
                return self._run(thread, saved["state"], saved["next"], (True, payload.resume))
            state = {**(saved["state"] if saved else {}), **(payload or {})}
            return self._run(thread, state, self._next(START, state) if START in self.g.edges else END)

    def get_state(self, config):
        saved = self.saver.load(self._thread(config))
        if not saved:
            return Snapshot({}, ())
        return Snapshot(saved["state"], (saved["next"],) if saved.get("next") else ())

    def update_state(self, config, values, as_node=None):
        thread = self._thread(config)
        with self._lock:
            saved = self.saver.load(thread) or {"state": {}, "next": None}
            self.saver.save(thread, {**saved["state"], **values}, saved.get("next"))