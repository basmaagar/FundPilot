"""« Arrêter » et la relecture vus de l'API : l'arrêt passe devant tout, l'accord ne vaut que pour la liste affichée.
Lancer :  python -m unittest api.test_controle"""
import json
import threading
import time
import unittest
from unittest import mock

from api.test_api import Base, W, web

from fastapi.testclient import TestClient
from services import portal, texts
from services.test_services import FakeJob, ready_session
from submitter import job as sjob

T = {"liste": [{"page": "Identité", "nature": "champ", "libelle": "CIN", "valeur": "AB123456", "cache": False}], "ecarts": [], "recapitulatif": True, "empreinte": "e1"}


class TestArretEtRelecture(Base):
    def setUp(self):
        super().setUp()
        self.c.get("/api/session")
        _, self.s = web.store.get(self.c.cookies["fp_sid"])
        self.job = FakeJob(pending={"type": "approve", "summary": "CIN AB123456", "transmis": T})
        self.job.fin, self.job.depot = threading.Lock(), None
        self.addCleanup(sjob.clean, self.job.name)
        self.s.ss.update(ready_session(), sel_programs=["intelaka"], sub_job={"intelaka": self.job.name},
                         dossier_out={"intelaka": {"files": {}, "report": {"ready_count": 1, "total": 1, "findings": []}}})

    def test_l_arret_n_attend_pas_l_action_en_cours(self):
        self.c.get("/api/portal/actifs")                      # la page a déjà son jeton
        with mock.patch.object(sjob, "arreter", return_value={"status": "arrete"}) as arreter, self.s.lock:      # une autre action occupe la session
            t0 = time.time()
            self.assertEqual(self.c.get("/api/portal/actifs").json(), {"runs": [{"id": "intelaka", "name": texts.pname("intelaka"), "relecture": True}]})
            r = self.c.post("/api/portal/intelaka/stop", headers=W)
            self.assertEqual((r.status_code, time.time() - t0 < 2), (200, True))
        arreter.assert_called_once_with(self.job.name)

    def test_seule_la_page_de_la_session_peut_arreter(self):
        nu = TestClient(web.app, base_url="http://127.0.0.1", headers=W, cookies={"fp_sid": self.c.cookies["fp_sid"]})
        autre = self.client()
        with mock.patch.object(sjob, "arreter") as arreter:
            self.assertEqual(nu.post("/api/portal/intelaka/stop").status_code, 403)
            self.assertEqual(nu.get("/api/portal/actifs").status_code, 403)
            self.assertEqual(autre.post("/api/portal/intelaka/stop", headers=W).status_code, 400)
            self.assertEqual(autre.get("/api/portal/actifs").json(), {"runs": []})
        arreter.assert_not_called()

    def test_l_accord_ne_vaut_que_pour_la_liste_affichee(self):
        v = self.c.get("/api/portal/intelaka").json()
        self.assertEqual(v["run"]["pending"]["transmis"], T)
        dire = lambda **k: self.c.post("/api/portal/intelaka/approve", headers=W, json=k).status_code
        self.assertEqual([dire(yes=True), dire(yes=True, empreinte="e0"), dire(yes=True, empreinte="")], [400, 400, 400])
        self.assertEqual(self.job.sent, [])
        self.assertEqual(dire(yes=True, empreinte="e1"), 200)
        self.assertEqual(dire(yes=False), 200)                # refuser est toujours possible
        self.assertEqual(self.job.sent, [{"value": True}, {"value": False}])

    def test_ce_que_dit_un_depot_arrete(self):
        for envoi, mots, parti in (("aucun", "Rien n'a été soumis", False), ("incertain", "peut-être parti", True), ("recu", "ne relancez pas", True), ("inconnu", "vérifiez", True)):
            self.job.state = {"events": [], "pending": None, "alive": False, "result": {"status": "arrete", "envoi": envoi, "etapes": 3, "trace": envoi != "inconnu", "summary": ""}}
            r = self.c.get("/api/portal/intelaka").json()["run"]
            self.assertEqual((r["running"], r["result"]["status"], r["result"]["sent"], r["result"]["steps_done"]), (False, "stopped", parti, 3))
            self.assertIn(mots, r["result"]["text"])
            self.assertEqual("n'a pas pu être inscrit" in r["result"]["text"], envoi == "inconnu")
            self.assertNotIn("AB123456", json.dumps(r))
        self.assertEqual(portal.actifs(self.s.ss), [])


if __name__ == "__main__":
    unittest.main()
