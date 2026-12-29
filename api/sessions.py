"""Sessions en mémoire, retrouvées par un cookie opaque. Rien n'est écrit sur disque : tout disparaît à l'arrêt du serveur ou après 12 h."""
import secrets
import threading
import time

from services import identity, portal, runtime

TTL_S = 12 * 3600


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
        for k in old:
            self.drop(k)
        if any(s.ss.get("sid") for s in live):
            identity.get_handoff().vault.purge_expired()     # photos du téléphone jamais reprises
            identity.get_handoff().stop_if_idle()            # plus aucun lien : on n'écoute plus le réseau
        for s in live:
            if s.lock.acquire(blocking=False):
                try:
                    identity.purge_images(s.ss)
                finally:
                    s.lock.release()

    def close(self):
        for k in list(self._all):
            self.drop(k)

    @staticmethod
    def _forget(s):
        with s.lock:
            portal.clean_jobs(s.ss)
            identity.drop_images(s.ss)
            if s.ss.get("sid"):
                identity.get_handoff().vault.withdraw(s.ss["sid"])
            runtime.get_assistant().delete(s.thread)
            s.ss.clear()
