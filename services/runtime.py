"""Objets lourds partagés par toutes les sessions de l'API (Streamlit garde les siens dans st.cache_resource)."""
import logging
import os
import threading
import tomllib
from functools import lru_cache
from pathlib import Path

from agents.graph import Deps
from agents.llm import LLM, GeminiLLM
from agents.runner import Assistant
from delivery import DeliveryServer, from_env
from kb import eligibility as elig
from rag.gemini import api_key
from rag.search import Retriever

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("fundpilot")
_lock = threading.RLock()
_delivery = None


def _load_secrets():
    """Même repli que Streamlit : GEMINI_API_KEY de .streamlit/secrets.toml, si l'environnement ne l'a pas. Jamais affichée."""
    try:
        k = tomllib.loads((ROOT / ".streamlit" / "secrets.toml").read_text(encoding="utf-8")).get("GEMINI_API_KEY")
    except (OSError, ValueError):
        return
    if k:
        os.environ.setdefault("GEMINI_API_KEY", str(k))


_load_secrets()


def get_delivery():
    """Envois approuvés (n8n, repli SMTP) et petit serveur que n8n rappelle. Désactivé sans configuration."""
    global _delivery
    with _lock:
        if _delivery is None:
            d = from_env()
            if d.enabled:
                try:
                    DeliveryServer(d, host=os.environ.get("FUNDPILOT_DELIVERY_HOST", "127.0.0.1"),
                                   port=int(os.environ.get("FUNDPILOT_DELIVERY_PORT", "8766"))).start()
                except OSError as e:                   # port déjà pris (Streamlit ouvert en même temps) : l'envoi marche quand même
                    log.warning("serveur de rappel des e-mails non démarré (%s)", type(e).__name__)
            _delivery = d
        return _delivery


def get_llm():
    """Le modèle, ou None sans clé : chaque appel a alors son repli déterministe."""
    k = api_key()
    return GeminiLLM(k) if k else None


@lru_cache(maxsize=1)
def _retriever():
    return Retriever()


def get_retriever():
    with _lock:
        return _retriever()


@lru_cache(maxsize=2)
def _assistant(key):
    return Assistant(Deps(kb=elig.load_kb(), retriever=get_retriever(), llm=GeminiLLM(key) if key else LLM(), key=key or None,
                          delivery=get_delivery(), lang="fr"))


def get_assistant():
    with _lock:
        return _assistant(api_key() or "")
