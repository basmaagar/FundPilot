"""One import point for the graph library: the real LangGraph when it can be imported, the built-in engine otherwise.

    from .lg import StateGraph, START, END, interrupt, Command, InMemorySaver, BACKEND

FUNDPILOT_GRAPH_BACKEND = auto (default) | langgraph (fail if it cannot be imported) | builtin
On Windows with application control, langchain_core may fail with "DLL load failed while importing _uuid_utils". We first try a
pure-Python stand-in for uuid_utils (only uuid7 is used); if LangGraph still cannot be imported (ormsgpack, xxhash...), the
built-in engine runs the same graph. BACKEND says which one is active; ERROR keeps the reason.
"""
import os
import secrets
import sys
import time
import types
import uuid

PREF = os.environ.get("FUNDPILOT_GRAPH_BACKEND", "auto").lower()
ERROR = None
SHIMMED_UUID = False


def _uuid7(timestamp=None, nanos=None):
    ms = int((timestamp if timestamp is not None else time.time()) * 1000)
    b = bytearray(ms.to_bytes(6, "big") + secrets.token_bytes(10))
    b[6] = (b[6] & 0x0F) | 0x70
    b[8] = (b[8] & 0x3F) | 0x80
    return uuid.UUID(bytes=bytes(b))


def _install_uuid_shim():
    compat = types.ModuleType("uuid_utils.compat")
    compat.uuid7, compat.uuid4, compat.UUID = _uuid7, uuid.uuid4, uuid.UUID
    top = types.ModuleType("uuid_utils")
    top.uuid7, top.uuid4, top.UUID, top.compat, top.__path__ = _uuid7, uuid.uuid4, uuid.UUID, compat, []
    sys.modules["uuid_utils"], sys.modules["uuid_utils.compat"] = top, compat


def _load_langgraph():
    global SHIMMED_UUID
    try:
        import uuid_utils.compat  # noqa: F401
    except (ImportError, OSError):
        _install_uuid_shim()
        SHIMMED_UUID = True
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt
    return StateGraph, START, END, interrupt, Command, InMemorySaver


if PREF != "builtin":
    try:
        StateGraph, START, END, interrupt, Command, InMemorySaver = _load_langgraph()
        BACKEND = "langgraph"
    except (ImportError, OSError) as e:
        if PREF == "langgraph":
            raise
        ERROR = f"{type(e).__name__}: {str(e)[:200]}"
        BACKEND = "builtin"
else:
    BACKEND = "builtin"

if BACKEND == "builtin":
    for _m in [m for m in sys.modules if m.split(".")[0] in ("langgraph", "langchain_core")]:
        del sys.modules[_m]                      # drop half-imported modules
    from .engine import END, START, Command, InMemorySaver, StateGraph, interrupt  # noqa: F401


def file_checkpointer(path="data/agents_sessions"):
    """A checkpointer that survives restarts (the state contains the identity data: opt-in only), or None."""
    if BACKEND == "langgraph":
        try:
            import sqlite3
            from pathlib import Path

            from langgraph.checkpoint.sqlite import SqliteSaver
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            return SqliteSaver(sqlite3.connect(str(path) + ".sqlite", check_same_thread=False))
        except (ImportError, OSError):
            return None
    from .engine import JsonFileSaver
    return JsonFileSaver(str(path) + ".json")