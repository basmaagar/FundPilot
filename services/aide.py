"""Panneaux d'aide : questions sourcées, comparaison des programmes, état du modèle et de la recherche."""
from kb import eligibility as elig
from rag.gemini import key_status

from . import ServiceError
from .texts import KB, program_card


def messages(state):
    return [{"role": "user" if m["role"] == "user" else "assistant", "text": m["text"][:1800]} for m in state.get("log", [])[-6:]]


def ask(A, thread, question):
    q = str(question or "").strip()[:2000]
    if not q:
        raise ServiceError("Écrivez votre question.")
    A.send(thread, q)


def compare(profile):
    results = elig.evaluate_all(profile, KB)
    return {"counts": {v: sum(r["verdict"] == v for r in results) for v in ("eligible", "unknown", "ineligible")},
            "programmes": [program_card(r, profile) for r in results]}


def settings(A, retriever):
    """Jamais les clés, seulement leur nombre."""
    ks, avail = key_status(), retriever.available()
    return {"keys": ks["configured"], "usable": ks["usable"], "search": avail, "stale": list(retriever.stale),
            "graph": "LangGraph" if A.backend == "langgraph" else "intégré"}
