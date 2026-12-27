"""Keeps a visitor's work across a browser refresh (F5).

Streamlit forgets `st.session_state` when the page is refreshed. We give the visitor a random session id, keep it in the URL
(`?sid=...`) and keep the few things worth keeping in the server's memory under that id:
the confirmed ID fields, the face-match result, the liveness result, the route and answers chosen on the Goal page, the programmes
kept for the dossier, and the dossier answers and files.

Memory only (never written to disk): it disappears when Streamlit is stopped or after 12 hours. Anyone who has the URL with the
`sid` can see this data on this machine, so do not share the address. Images are never kept here."""
import re
import secrets
import time

import streamlit as st

KEYS = ("confirmed", "face", "liveness", "dossiers", "dossier_out", "goal_route", "goal_profile", "sel_programs", "stage_asst", "_goal_sig", "_route_sig", "_seen_chat",
        "prog_pick", "prog_answers", "prog_asked")
TTL_S = 12 * 3600
_OK = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


@st.cache_resource
def _store():
    return {}


def _purge(store):
    now = time.time()
    for k in [k for k, v in store.items() if now - v["t"] > TTL_S]:
        store.pop(k, None)


def sid(ss):
    """The session id: from this session, else from the URL (after a refresh), else a new one. Also written back to the URL."""
    s = ss.get("sid")
    if not s:
        q = st.query_params.get("sid")
        s = q if isinstance(q, str) and _OK.match(q) else secrets.token_urlsafe(16)
        ss["sid"] = s
    if st.query_params.get("sid") != s:
        st.query_params["sid"] = s
    return s


def restore(ss):
    """Call at the top of every page: brings back what was saved for this session id."""
    s = sid(ss)
    store = _store()
    _purge(store)
    saved = store.get(s)
    if saved:
        for k in KEYS:
            if k in saved["data"] and k not in ss:
                ss[k] = saved["data"][k]
    return s


def save(ss):
    """Call after something worth keeping changed (cheap: it only copies references)."""
    _store()[sid(ss)] = {"t": time.time(), "data": {k: ss[k] for k in KEYS if k in ss}}


def reset(ss):
    """Forget everything for this visitor and start a new session id."""
    _store().pop(ss.get("sid"), None)
    for k in KEYS + ("sid", "pf_ver"):
        ss.pop(k, None)
    return sid(ss)