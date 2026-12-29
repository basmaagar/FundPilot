"""La durée de vie des photos d'identité : supprimées dès la vérification réussie, au rechargement, à l'expiration et à la sortie, même quand une étape
tombe en panne ; et jamais écrites sur le disque, même un instant.
Lancer :  python -m unittest api.test_duree"""
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from api.test_api import Base, W, web                       # d'abord : il neutralise les clés et n8n

import cv2
import numpy as np
from fastapi.testclient import TestClient

from api.sessions import Store
from dossier import sample
from services import ServiceError, identity, portal, runtime

CARTE = np.full((540, 856, 3), 190, np.uint8)
JPG = cv2.imencode(".jpg", CARTE)[1].tobytes()
OUVERTS, _ECOUTE = [], [False]


def _ouvre(evenement, args):
    """Tous les fichiers ouverts en écriture par ce processus, même supprimés aussitôt."""
    if _ECOUTE[0] and evenement == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        mode, drapeaux = args[1], args[2]
        if (isinstance(mode, str) and set(mode) & set("wax+")) or (mode is None and isinstance(drapeaux, int) and drapeaux & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)):
            OUVERTS.append(os.fsdecode(args[0]))


sys.addaudithook(_ouvre)


def lecture():
    f = lambda v: {"value": v, "conf": .95, "source": "box"}
    return ({"front": CARTE, "back": CARTE}, {k: {"ok": True, "problems": []} for k in ("front", "back")},
            {"front": {"fields": {k: f(v) for k, v in sample.SAMPLE_IDENTITY["data"].items()}, "flags": []}, "back": {"fields": {}, "flags": [], "mrz": None}}, "")


class Duree(Base):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(identity, "read_card", return_value=lecture()),
                  mock.patch.object(identity, "compare_face", return_value=({"match": True, "score": .61, "threshold": .36, "backend": "test"}, "")),
                  mock.patch.object(identity, "check_pose", return_value=(True, .31, .02))):
            p.start()
            self.addCleanup(p.stop)
        self.vault = identity.get_handoff().vault

    def session(self, telephone=False):
        ss = {}
        sid = identity._vault(ss) and ss["sid"]
        self.vault.record_consent(sid)
        if telephone:
            for slot in ("front", "back", "selfie"):
                self.vault.put_image(sid, slot, JPG)
        else:
            for side in ("front", "back"):
                identity.set_photo(ss, side, JPG)
        return ss

    def jusqu_au_visage(self, ss):
        identity.read(ss)
        identity.confirm(ss, sample.SAMPLE_IDENTITY["data"])
        identity.set_face(ss, JPG)

    def pose(self, ss, i):
        """La route elle-même : c'est elle qui supprime les photos à la dernière pose réussie."""
        return web.identity_pose(SimpleNamespace(ss=ss), i, SimpleNamespace(file=io.BytesIO(JPG)))

    def images(self, ss):
        """Ce qui reste d'une photo ou d'une lecture brute, en session comme dans le coffre."""
        return [k for k in identity.IMAGES if k in ss] + self.vault.received(ss["sid"])

    def test_supprimees_des_que_l_identite_est_verifiee(self):
        for telephone in (False, True):
            ss = self.session(telephone)
            if telephone:
                identity.take_phone(ss)
                self.assertEqual(self.vault.received(ss["sid"]), [])       # le coffre est vidé avant même la lecture
            self.jusqu_au_visage(ss)
            self.vault.put_image(ss["sid"], "selfie", JPG)                 # une photo arrivée entre-temps
            self.pose(ss, 0)
            self.assertIn("cards", ss)
            self.pose(ss, 1)
            self.assertTrue(identity.verified(ss))
            self.assertEqual(self.images(ss), [])
            self.assertEqual(ss["confirmed"]["cin_number"], sample.SAMPLE_IDENTITY["data"]["cin_number"])
            self.assertFalse([k for k, v in ss.items() if isinstance(v, (bytes, np.ndarray))])
            self.assertTrue(identity.view(ss)["verified"])                 # l'écran fonctionne sans elles

    def test_une_verification_ratee_garde_les_photos_pour_un_nouvel_essai_puis_les_supprime(self):
        ss = self.session()
        self.jusqu_au_visage(ss)
        with mock.patch.object(identity, "check_pose", return_value=None):
            self.pose(ss, 0)
            self.pose(ss, 1)
        self.assertIn("cards", ss)
        identity.purge_images(ss)
        self.assertIn("cards", ss)
        ss["img_t"] = time.time() - 31 * 60
        identity.purge_images(ss)
        self.assertEqual(self.images(ss), [])

    def test_une_panne_du_coffre_ne_garde_pas_les_photos_de_la_session(self):
        ss = self.session()
        self.jusqu_au_visage(ss)
        self.vault.put_image(ss["sid"], "selfie", JPG)
        self.pose(ss, 0)
        with mock.patch.object(self.vault, "purge_session", side_effect=OSError("AB123456")), self.assertLogs("fundpilot.identity", "WARNING") as vu:
            self.pose(ss, 1)
        self.assertTrue(identity.verified(ss))
        self.assertFalse([k for k in identity.IMAGES if k in ss])
        self.assertNotIn("AB123456", str(vu.output))
        self.vault.store.purge_expired(-1)                                 # la durée maximale prend le relais
        self.assertEqual(self.images(ss), [])

    def test_une_photo_du_telephone_illisible_vide_quand_meme_le_coffre(self):
        ss = self.session(telephone=True)
        with mock.patch.object(identity, "clean_image", side_effect=ServiceError("illisible")), self.assertRaises(ServiceError):
            identity.take_phone(ss)
        self.assertEqual(self.images(ss), [])

    def test_a_la_sortie_chaque_session_est_videe_meme_si_tout_tombe_en_panne(self):
        magasin, sessions = Store(), []
        for _ in range(3):
            _, s = magasin.get(None)
            s.ss.update(self.session(telephone=True))
            identity.set_photo(s.ss, "front", JPG)
            sessions.append((s, s.ss["sid"]))
        with mock.patch.object(portal, "clean_jobs", side_effect=RuntimeError("AB123456")), mock.patch.object(identity, "drop_images", side_effect=RuntimeError), \
                mock.patch.object(runtime, "get_assistant", side_effect=RuntimeError), self.assertLogs("fundpilot.api", "ERROR") as vu:
            magasin.close()
        for s, sid in sessions:
            self.assertEqual((s.ss, self.vault.received(sid)), ({}, []))
        self.assertNotIn("AB123456", str(vu.output))

    def test_le_nettoyage_regulier_continue_apres_une_panne(self):
        magasin = Store()
        vieux = []
        for _ in range(2):
            _, s = magasin.get(None)
            s.ss.update(self.session())
            s.ss["img_t"] = time.time() - 3600
            vieux.append(s.ss)
        vrai, n = identity.purge_images, []

        def capricieux(ss, *a):
            n.append(1)
            if len(n) == 1:
                raise RuntimeError
            return vrai(ss, *a)
        with mock.patch.object(identity, "purge_images", capricieux), mock.patch.object(self.vault, "purge_expired", side_effect=OSError), self.assertLogs("fundpilot.api", "ERROR"):
            magasin.sweep()
        self.assertEqual([bool(self.images(ss)) for ss in vieux], [True, False])
        magasin.sweep()                                                    # la minute suivante
        self.assertEqual([bool(self.images(ss)) for ss in vieux], [False, False])

    def test_l_arret_du_serveur_et_le_rechargement_de_la_page(self):
        envoie = lambda c: [c.post(f"/api/identity/photo/{f}", headers=W, files={"file": ("a.jpg", JPG, "image/jpeg")}) for f in ("front", "back")]
        ss = lambda c: web.store.get(c.cookies["fp_sid"])[1].ss
        self.c.get("/api/session")
        self.assertEqual([r.status_code for r in envoie(self.c)], [200, 200])
        self.assertIn("uploads", ss(self.c))
        self.c.post("/api/session/open", headers=W)
        self.assertEqual(self.images({**ss(self.c), "sid": ss(self.c)["sid"]}), [])
        envoie(self.c)
        garde = ss(self.c)
        with TestClient(web.app, base_url="http://127.0.0.1"):             # démarre puis arrête l'application, comme Ctrl+C
            pass
        self.assertEqual((garde, web.store._all), ({}, {}))


class TestDisque(Base):
    """Avec les vrais traitements d'image (détection, redressement, lecture locale) : aucun fichier écrit pendant tout le passage des photos."""

    def test_aucune_photo_ne_touche_le_disque(self):
        rng = np.random.default_rng(1)                                     # du bruit : une photo de plus de 1 Mo, taille où un serveur web passe par un fichier
        photo = cv2.imencode(".jpg", rng.integers(0, 255, (1400, 2100, 3), np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()
        self.assertGreater(len(photo), 1024 * 1024)
        self.c.get("/api/session")
        self.c.get("/api/identity")
        temporaire = Path(tempfile.gettempdir())
        avant = set(os.listdir(temporaire))
        carte = np.full((540, 856, 3), 235, np.uint8)
        for i in range(8):
            cv2.putText(carte, "SPECIMEN 123", (260, 60 + 55 * i), cv2.FONT_HERSHEY_SIMPLEX, 1, (20, 20, 20), 2)
        jpg = cv2.imencode(".jpg", carte)[1].tobytes()
        for moteur in ("tesseract", "rapidocr"):
            identity.read_card(jpg, jpg, True, moteur)                     # les modèles se chargent avant l'écoute
        del OUVERTS[:]
        _ECOUTE[0] = True
        try:
            for face in ("front", "back"):
                r = self.c.post(f"/api/identity/photo/{face}", headers=W, files={"file": ("a.jpg", photo, "image/jpeg")})
                self.assertEqual(r.status_code, 200, r.text)
            for face in ("front", "back"):
                self.c.post(f"/api/identity/photo/{face}", headers=W, files={"file": ("a.jpg", jpg, "image/jpeg")})
            self.c.post("/api/identity/read", headers=W, json={})
            for moteur in ("tesseract", "rapidocr"):
                identity.read_card(jpg, jpg, True, moteur)
        finally:
            _ECOUTE[0] = False
        journaux = ("audit.jsonl", "journal.sqlite", "nul", "null")        # aucun ne contient de photo ; « nul » : la sortie d'un programme
        self.assertEqual([p for p in OUVERTS if not p.lower().endswith(journaux)], [])
        self.assertEqual([n for n in set(os.listdir(temporaire)) - avant if n.startswith("tess_")], [])


if __name__ == "__main__":
    unittest.main()
