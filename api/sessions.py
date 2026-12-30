"""Sessions en mémoire, retrouvées par un cookie opaque. Rien n'est écrit sur disque : tout disparaît à l'arrêt du serveur ou après 12 h."""
import logging
import secrets
import threading
import time
from contextlib import contextmanager

from services import identity, portal, revue, runtime

TTL_S = 12 * 3600
log = logging.getLogger("fundpilot.api")


@contextmanager
def _each(what):
    """Des étapes d'effacement indépendantes : chacune est tentée. Une panne est notée par son type seul (un message pourrait contenir une saisie)."""
    def step(fn, *args):
        try:
            fn(*args)
        except Exception as e:
            log.error("%s : %s", what, type(e).__name__)
    yield step


class Session:
    def __init__(self):
        self.ss, self.lock, self.seen = {}, threading.Lock(), time.time()     # Lock : pris et rendu par des fils différents
        self.token = secrets.token_urlsafe(32)           # exigé pour écrire ; donné à la page seulement, jamais dans un cookie
        self.thread = secrets.token_urlsafe(16)          # fil de l'assistant ; distinct du cookie, qui ne sort jamais d'ici


class Store:
    def __init__(self):
        self._all, self._lock = {}, threading.Lock()

    def get(self, sid):
        """(identifiant, session) : celle du cookie, ou une nouvelle."""
        with self._lock:
            s = self._all.get(sid or "")
            if s is None:
                sid, s = secrets.token_urlsafe(32), Session()
                self._all[sid] = s
            s.seen = time.time()
            return sid, s

    def knows(self, sid, token):
        """Le jeton est-il celui de cette session ? Ne crée rien et ne prolonge rien."""
        with self._lock:
            s = self._all.get(sid or "")
        return s is not None and secrets.compare_digest(s.token.encode(), (token or "").encode())

    def drop(self, sid):
        with self._lock:
            s = self._all.pop(sid, None)
        if s:
            self._forget(s)

    def sweep(self):
        """Images trop vieilles et sessions expirées. Une session occupée est vue au passage suivant."""
        now = time.time()
        with self._lock:
            old = [k for k, s in self._all.items() if now - s.seen > TTL_S]
            live = [s for k, s in self._all.items() if k not in old]
        with _each("nettoyage") as step:                     # une étape en panne n'empêche jamais les suivantes d'effacer
            for k in old:
                step(self.drop, k)
            for s in live:
                if s.lock.acquire(blocking=False):
                    try:
                        step(identity.purge_images, s.ss)
                    finally:
                        s.lock.release()
            if any(s.ss.get("sid") for s in live):
                step(lambda: identity.get_handoff().vault.purge_expired())     # photos du téléphone jamais reprises
                step(lambda: identity.get_handoff().stop_if_idle())            # plus aucun lien : on n'écoute plus le réseau

    def close(self):
        with _each("arrêt") as step:
            for k in list(self._all):
                step(self.drop, k)

    @staticmethod
    def _forget(s):
        with s.lock, _each("fin de session") as step:
            sid = s.ss.get("sid")
            step(identity.drop_images, s.ss)                 # d'abord les images
            if sid:
                step(lambda: identity.get_handoff().vault.withdraw(sid))
            step(portal.clean_jobs, s.ss)
            step(revue.oublier, s.ss)
            step(lambda: runtime.get_assistant().delete(s.thread))
            s.ss.clear()
