"""Aucune image d'identité n'atteint un client réseau : ni par défaut, ni avec toutes les variables d'environnement activées.
Toute sortie réseau du processus est piégée (sockets et urllib) ; rien n'est réellement envoyé.
Lancer :  python -m unittest identity.test_sans_reseau"""
import ast
import inspect
import os
import socket
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from services import test_services as T                     # d'abord : il neutralise les clés et n8n

import numpy as np

from identity import ocr_extract as ocr
from identity.test_ocr_engines import FakeEngines
from rag import gemini
from services import identity
from storage import net

ROOT = Path(__file__).resolve().parent.parent
TOUT = {"GEMINI_API_KEYS": "fausse-cle", "GEMINI_API_KEY": "fausse-cle", "GOOGLE_API_KEY": "fausse-cle", "GEMINI_MODEL": "m", "GEMINI_VISION_MODEL": "m",
        "FUNDPILOT_GEMINI_VISION": "1", "FUNDPILOT_N8N_URL": "http://n8n.test/webhook", "N8N_WEBHOOK_URL": "http://n8n.test/webhook",
        "FUNDPILOT_SECRET": "s", "SMTP_HOST": "smtp.test", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "FUNDPILOT_DELIVERY_FALLBACK": "smtp"}


class Sortie(AssertionError):
    pass


class Piege:
    """Note et refuse chaque tentative de connexion ou de requête."""

    def __enter__(self):
        self.vus = []

        def non(nom):
            def f(*a, **k):
                self.vus.append(nom)
                raise Sortie(nom)
            return f
        self.p = [mock.patch.object(socket.socket, "connect", non("connect")), mock.patch.object(socket.socket, "connect_ex", non("connect_ex")),
                  mock.patch.object(socket.socket, "sendto", non("sendto")), mock.patch.object(socket, "create_connection", non("create_connection")),
                  mock.patch.object(urllib.request, "urlopen", non("urlopen")), mock.patch.object(gemini, "_post", non("gemini"))]
        for p in self.p:
            p.start()
        return self

    def __exit__(self, *a):
        for p in self.p:
            p.stop()


class TestSansReseau(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        from storage.handoff import Handoff
        from storage.memory import MemoryStore
        from storage.vault import Vault
        h = Handoff(Vault(MemoryStore(), 1800, self.tmp.name + "/audit.jsonl"), port=0, public_host="127.0.0.1", secret_path=self.tmp.name + "/k")
        # l'adresse Wi-Fi se devine avec un « connect » UDP qui n'envoie rien : remplacé, pour que le piège ne voie que de vraies sorties
        for p in (mock.patch.object(identity, "get_handoff", lambda: h), mock.patch.object(net, "candidates", lambda: [])):
            p.start()
            self.addCleanup(p.stop)

    def parcours(self):
        """Toute l'étape identité avec une carte illisible : c'est là que l'ancien secours partait chez Gemini."""
        photo = identity.encode(np.random.default_rng(3).integers(0, 255, (540, 856, 3), np.uint8))
        visage = np.zeros((1, 4), np.float32)
        visage[0, 0] = 1
        moteur = mock.Mock(default_threshold=.3)
        moteur.name, moteur.embed.return_value = "test", (visage[0], None)
        ss = {"id_settings": {"engine": "a", "use_gemini": True, "backend": next(iter(identity.face_match.BACKENDS)), "cropped": True}}
        with FakeEngines(a=("", 0)), Piege() as piege, mock.patch.object(identity, "get_backend", lambda n: moteur), \
                mock.patch.object(identity.face_match, "embed_id_card", return_value=(visage[0], None)), \
                mock.patch.object(identity, "check_pose", return_value=(True, .3, 0.)):
            identity.consent(ss, True)
            identity.set_settings(ss, {"use_gemini": True, "cropped": True})
            identity.set_photo(ss, "front", photo)
            identity.set_photo(ss, "back", photo)
            identity.read(ss)
            self.assertIn("ocr", ss)                        # la lecture a bien eu lieu, et n'a rien trouvé
            self.assertEqual(len(identity.unread(ss)), len(identity.FORM_ORDER))
            identity.view(ss)
            identity.confirm(ss, {"last_name": "BENNANI", "manual_ok": True})
            identity.set_face(ss, photo)
            for i in range(2):
                identity.set_pose(ss, i, photo)
            self.assertTrue(identity.verified(ss))
        self.assertEqual(piege.vus, [])

    def test_par_defaut(self):
        self.parcours()

    def test_toutes_les_variables_activees(self):
        with mock.patch.dict(os.environ, TOUT):
            self.assertTrue(gemini.api_key())               # une clé est bien configurée : seul le code empêche l'envoi
            self.parcours()

    def test_le_piege_voit_bien_une_sortie(self):
        with Piege() as piege, mock.patch.dict(os.environ, TOUT):
            with self.assertRaises(Sortie):
                gemini.generate("bonjour")
            with self.assertRaises(Sortie):
                socket.create_connection(("192.0.2.1", 80))
        self.assertEqual(piege.vus, ["gemini", "create_connection"])

    def test_le_client_gemini_ne_sait_pas_envoyer_d_image(self):
        self.assertNotIn("images", inspect.signature(gemini.generate).parameters)
        self.assertNotIn("inline_data", inspect.getsource(gemini))
        self.assertFalse((ROOT / "identity" / "ocr_fallback.py").exists())
        for f in (ocr.read_fields, ocr.best_mrz, ocr.read_front, ocr.read_back, identity.read_card):
            self.assertNotIn("fallback", inspect.signature(f).parameters)

    def test_aucun_module_d_identite_n_importe_de_client_reseau(self):
        interdits = {"rag", "urllib", "requests", "httpx", "aiohttp", "http", "smtplib", "socket", "google", "delivery"}
        fichiers = [p for p in (ROOT / "identity").glob("*.py") if not p.name.startswith("test_")] + [ROOT / "services" / "identity.py", ROOT / "pages" / "4_Identite.py"]
        self.assertGreater(len(fichiers), 5)
        for p in fichiers:
            for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                noms = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                if p.name == "face_match.py" and noms == ["urllib.request"]:      # seulement pour télécharger les modèles, une fois
                    continue
                self.assertFalse(interdits & {x.split(".")[0] for x in noms}, f"{p.name} : {noms}")
        appels = [n for n in ast.walk(ast.parse((ROOT / "identity" / "face_match.py").read_text(encoding="utf-8")))
                  if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("Request", "urlopen")]
        self.assertEqual(len(appels), 2)
        for n in appels:                                    # ni corps ni méthode : une simple lecture
            self.assertLessEqual({k.arg for k in n.keywords}, {"headers", "timeout"})
            self.assertEqual(len(n.args), 1)


if __name__ == "__main__":
    unittest.main()
