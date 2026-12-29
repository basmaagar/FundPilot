"""Le lien du téléphone : un seul téléphone, durée courte, essais limités, hôte et origine vérifiés, et aucune écoute du réseau sans lien.
Lancer :  python -m unittest storage.test_lien"""
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

from storage import handoff
from storage.handoff import Handoff
from storage.memory import MemoryStore
from storage.vault import Vault, new_session_id

JPG = cv2.imencode(".jpg", np.full((40, 64, 3), 180, np.uint8))[1].tobytes()
MOI, AUTRE = "Telephone/1", "Telephone/2"


class TestLien(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.vault = Vault(MemoryStore(), 1800, Path(self.tmp.name) / "audit.jsonl")
        self.h = Handoff(self.vault, "127.0.0.1", 0, "127.0.0.1", self.tmp.name + "/k", page="<h1>page</h1>").start()
        self.addCleanup(self.h.stop)
        self.sid = new_session_id()
        self.vault.record_consent(self.sid)

    def go(self, path, data=None, agent=MOI, **headers):
        """-> (code, texte)"""
        r = urllib.request.Request(self.h.base_url() + path, data=data, headers={"User-Agent": agent, **headers})
        try:
            with urllib.request.urlopen(r, timeout=10) as x:
                return x.status, x.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def lien(self, **k):
        return self.h.create_link(self.sid, **k).rsplit("/", 1)[1]

    def test_le_premier_telephone_garde_le_lien(self):
        t = self.lien()
        self.assertEqual(self.go(f"/c/{t}")[0], 200)
        self.assertEqual(self.go(f"/c/{t}", agent=AUTRE)[0], 403)
        self.assertEqual(self.go(f"/api/slots/{t}", agent=AUTRE)[0], 403)
        self.assertEqual(self.go(f"/api/status/{t}", agent=AUTRE)[0], 403)
        code, text = self.go(f"/api/slots/{t}")
        self.assertEqual(code, 200)
        envoi = json.loads(text)["slots"]["front"]["url"]
        self.assertEqual(self.go(envoi, JPG, agent=AUTRE)[0], 403)      # même avec l'adresse d'envoi signée
        self.assertEqual(self.vault.received(self.sid), [])
        self.assertEqual(self.go(envoi, JPG)[0], 200)
        self.assertEqual(self.vault.received(self.sid), ["front"])

    def test_le_lien_meurt_quand_il_a_servi_ou_est_remplace(self):
        t = self.lien()
        envoi = json.loads(self.go(f"/api/slots/{t}")[1])["slots"]["front"]["url"]
        self.h.revoke(self.sid)                                          # l'ordinateur a pris les photos
        self.assertEqual(self.go(f"/c/{t}")[0], 403)
        self.assertEqual(self.go(envoi, JPG)[0], 403)
        self.assertEqual(self.vault.received(self.sid), [])
        ancien = self.lien()
        nouveau = self.lien()
        self.assertEqual((self.go(f"/c/{ancien}")[0], self.go(f"/c/{nouveau}")[0]), (403, 200))

    def test_un_lien_d_avant_le_redemarrage_ne_vaut_plus_rien(self):
        t = self.lien()
        with self.h._lock:
            self.h._links.clear()
        self.assertEqual(self.go(f"/c/{t}")[0], 403)

    def test_duree_courte(self):
        t = self.lien(ttl_s=3)
        self.assertEqual(self.go(f"/c/{t}")[0], 200)
        time.sleep(4.1)
        self.assertEqual(self.go(f"/c/{t}")[0], 403)
        t, vrai = self.lien(), time.time()                               # dix minutes par défaut
        for plus_tard, code in ((590, 200), (601, 403)):
            with mock.patch.object(handoff.time, "time", return_value=vrai + plus_tard):
                self.assertEqual(self.go(f"/c/{t}")[0], code, plus_tard)

    def test_essais_limites(self):
        bon = self.lien()
        for i in range(handoff.MAX_WRONG):
            self.assertEqual(self.go(f"/c/faux{i}.jeton")[0], 403)
        self.assertEqual(self.go("/c/encore.un")[0], 429)
        self.assertEqual(self.go(f"/c/{bon}")[0], 429)                   # cette adresse attend, même avec le bon lien
        with mock.patch.object(handoff.time, "time", return_value=time.time() + handoff.WRONG_WINDOW_S + 1):
            self.assertNotEqual(self.go("/c/faux.jeton")[0], 429)

    def test_nombre_d_envois_limite(self):
        envoi = json.loads(self.go(f"/api/slots/{self.lien()}")[1])["slots"]["front"]["url"]
        codes = [self.go(envoi, JPG)[0] for _ in range(handoff.MAX_UPLOADS + 2)]
        self.assertEqual(codes, [200] * handoff.MAX_UPLOADS + [429] * 2)

    def test_hote_et_origine(self):
        t = self.lien()
        for tete in ({"Host": "evil.example"}, {"Host": f"evil.example:{self.h.port}"}, {"Host": "8.8.8.8"}, {"Origin": "http://evil.example"}, {"Origin": "null"}):
            for chemin in ("/ping", f"/c/{t}", f"/api/slots/{t}"):
                self.assertEqual(self.go(chemin, **tete)[0], 403, (tete, chemin))
        envoi = json.loads(self.go(f"/api/slots/{t}")[1])["slots"]["front"]["url"]
        self.assertEqual(self.go(envoi, JPG, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.go(envoi, JPG, Origin=self.h.base_url())[0], 200)

    def test_l_ecoute_s_arrete_avec_le_dernier_lien(self):
        self.lien(ttl_s=5)
        self.assertFalse(self.h.stop_if_idle())
        with mock.patch.object(handoff.time, "time", return_value=time.time() + 6):
            self.assertFalse(self.h.stop_if_idle())                      # deux minutes de plus, pour répondre « ce lien a expiré »
        with mock.patch.object(handoff.time, "time", return_value=time.time() + 6 + handoff.GRACE_S):
            self.assertTrue(self.h.stop_if_idle())
        with self.assertRaises(urllib.error.URLError):
            urllib.request.urlopen(self.h.base_url() + "/ping", timeout=3)
        self.lien()                                                      # un nouveau lien la rouvre
        self.assertFalse(self.h.stop_if_idle())
        self.assertEqual(self.go("/ping")[0], 200)

    def test_sans_lien_demande_rien_n_ecoute(self):
        from services import test_services as T  # noqa: F401 - neutralise les clés
        from services import identity
        with mock.patch.object(identity.storage, "get_vault", lambda: self.vault), mock.patch.object(Handoff, "start") as start, mock.patch("pathlib.Path.mkdir"), \
                mock.patch.object(handoff.Path, "exists", return_value=True), mock.patch.object(handoff.Path, "read_bytes", return_value=b"k" * 32):
            h = identity._handoff.__wrapped__()
            start.assert_not_called()
            with mock.patch.object(identity, "get_handoff", lambda: h):
                ss = {}
                identity.consent(ss, True)
                identity.view(ss)
                start.assert_not_called()
                identity.phone_link(ss)
                start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
