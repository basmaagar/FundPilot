"""La revue du dossier par HTTP : démarrer, suivre, arrêter, accepter. Sans réseau ; le modèle est faux.   python -m unittest api.test_revue"""
import threading
import time
import unittest
from unittest import mock

from api import test_api as A                              # d'abord : il neutralise les clés et n8n

from api import app as web
from dossier import agent as dag
from services import revue as service
from services import snippets

DOCS = ("Business_plan.docx", "Previsions_financieres.docx", "CV_porteur_de_projet.docx")


class TestRevue(A.Base):
    def construit(self, **record):
        self.ready(**record)
        self.ok(self.c.post("/api/dossier/intelaka/build", json={"gaps": True}))
        for _ in range(300):
            d = self.ok(self.c.get("/api/dossier"))["desks"][0]
            if not d["build"]["running"]:
                break
            time.sleep(.05)
        self.assertEqual(d["build"]["error"], "")
        self.fichiers = dict(self.session().ss["dossier_out"]["intelaka"]["files"])
        return d

    def demarrer(self, **data):
        return self.ok(self.c.post("/api/revue/demarrer", json={"programme": "intelaka", **data}))

    def finir(self, v):
        """Comme l'écran : relève les évènements jusqu'à la fin, sans jamais redemander les anciens."""
        fil = list(v["evenements"])
        for _ in range(400):
            v = self.ok(self.c.get(f"/api/revue/{v['id']}/evenements", params={"apres": fil[-1]["n"] if fil else 0}))
            fil += v["evenements"]
            if v["etat"] != "en_cours":
                break
            time.sleep(.05)
        self.assertEqual([x["n"] for x in fil], list(range(1, len(fil) + 1)))
        return v, fil

    def refuse(self, r, mot, code=400):
        self.assertEqual(r.status_code, code, r.text)
        self.assertIn(mot, r.json()["error"])

    def out(self):
        return self.session().ss["dossier_out"]["intelaka"]

    def test_demarrer_suivre_accepter(self):
        d = self.construit()
        self.assertEqual((d["revue"]["possible"], d["revue"]["documents"], d["revue"]["modele"], d["revue"]["defaut"], d["revue"]["id"]), (True, 3, False, "automatique", ""))
        v, fil = self.finir(self.demarrer())
        self.assertEqual((v["etat"], v["mode"], v["appels"], v["decision"]), ("terminee", "automatique", 0, None))
        self.assertEqual(fil[-1]["role"], "resultat")
        self.assertEqual(self.out()["files"], self.fichiers)                     # rien n'est remplacé sans clic
        self.assertEqual(self.ok(self.c.get("/api/dossier"))["desks"][0]["revue"]["id"], v["id"])
        v = self.ok(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "accepter"}))
        self.assertEqual((v["decision"], v["perimee"]), ("acceptee", False))
        neufs = self.out()["files"]
        for n in DOCS[:2]:
            self.assertIn("Lecture des prévisions" if n.startswith("Prev") else "Pièces à joindre", dag._docx_text(neufs[n]))
        self.assertEqual({n for n in neufs if neufs[n] != self.fichiers.get(n)}, set(DOCS[:2]))      # seuls les documents révisés changent
        recu = self.c.get(f"/api/dossier/intelaka/files/{DOCS[0]}")
        self.assertEqual(recu.content, neufs[DOCS[0]])
        self.refuse(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "garder"}), "Il n'y a pas de version")

    def test_les_textes_acceptes_ne_deviennent_reutilisables_qu_au_clic(self):
        self.construit()
        v, _ = self.finir(self.demarrer())
        v = self.ok(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "accepter"}))
        self.assertEqual({x["kind"] for x in v["reutilisables"]}, {"project_description", "cv_profile"})
        self.assertEqual(snippets.texts(), {})
        x = v["reutilisables"][0]
        self.ok(self.c.post(f"/api/snippets/{x['kind']}", json={"text": x["text"], "confirm": True}))
        self.assertIn(x["kind"], snippets.texts())

    def test_garder_ses_versions(self):
        self.construit()
        v, _ = self.finir(self.demarrer())
        v = self.ok(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "garder"}))
        self.assertEqual((v["decision"], v["reutilisables"], self.out()["files"]), ("gardee", [], self.fichiers))

    def test_modifier_garde_les_mots_de_la_personne_et_signale_l_inconnu(self):
        self.construit()
        v, _ = self.finir(self.demarrer())
        url = f"/api/revue/{v['id']}/accepter"
        for textes, mot in (({"identite": "x"}, "inconnu"), ({"marche": ""}, "vide"), ({"marche": "a" * 4001}, "dépasse"), ("x", "inconnu"), ({"marche": 3}, "inconnu")):
            self.refuse(self.c.post(url, json={"choix": "modifier", "textes": textes}), mot)
        self.assertEqual(self.out()["files"], self.fichiers)
        mien = "Nos 45 clients réguliers de Marrakech achètent déjà au marché."
        v = self.ok(self.c.post(url, json={"choix": "modifier", "textes": {"marche": mien}}))
        self.assertEqual(v["decision"], "modifiee")
        self.assertIn(mien, dag._docx_text(self.out()["files"][DOCS[0]]))
        self.assertTrue(any("45" in x for x in v["avertissements"]) and any("Marrakech" in x for x in v["avertissements"]))

    def test_un_dossier_reconstruit_perime_la_revue(self):
        self.construit()
        v, _ = self.finir(self.demarrer())
        self.construit()
        self.assertTrue(self.ok(self.c.get(f"/api/revue/{v['id']}/evenements"))["perimee"])
        self.refuse(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "accepter"}), "reconstruit")
        self.assertEqual(self.out()["files"], self.fichiers)

    def test_arreter_pendant_un_appel_sans_attendre_la_session(self):
        self.construit()
        parti, lacher = threading.Event(), threading.Event()
        self.addCleanup(lacher.set)

        def bloque(*a):
            parti.set()
            lacher.wait(20)
            return "{}"
        with mock.patch.object(web, "api_key", return_value="cle-fausse"), mock.patch.object(service, "modele_de", return_value=bloque):
            v = self.demarrer(mode="modele")
            self.assertTrue(parti.wait(10))
            self.refuse(self.c.post("/api/revue/demarrer", json={"programme": "intelaka"}), "déjà en cours")
        with self.session().lock:                           # une autre action occupe la session
            v = self.ok(self.c.post(f"/api/revue/{v['id']}/arreter"))
        self.assertEqual((v["etat"], v["resultat"], v["mode"]), ("arretee", None, "modele"))
        self.assertEqual(self.out()["files"], self.fichiers)
        self.refuse(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "accepter"}), "Il n'y a pas de version")

    def test_les_refus(self):
        self.ready()
        self.refuse(self.c.post("/api/revue/demarrer", json={"programme": "intelaka"}), "Construisez d'abord")
        self.construit()
        self.refuse(self.c.post("/api/revue/demarrer", json={"programme": "intelaka", "mode": "modele"}), "clé Gemini")
        self.refuse(self.c.post("/api/revue/demarrer", json={"programme": "intelaka", "mode": "autre"}), "Mode inconnu")
        self.refuse(self.c.post("/api/revue/demarrer", json={"programme": "autre"}), "n'est pas retenu")
        v, _ = self.finir(self.demarrer())
        self.refuse(self.c.post(f"/api/revue/{v['id']}/accepter", json={"choix": "autre"}), "Choix inconnu")
        self.refuse(self.c.get("/api/revue/inconnue/evenements"), "n'existe plus")

    def test_la_revue_reste_dans_sa_session_et_son_jeton(self):
        self.construit()
        v, _ = self.finir(self.demarrer())
        autre = self.client()
        self.refuse(autre.get(f"/api/revue/{v['id']}/evenements"), "n'existe plus")
        nu = A.TestClient(web.app, base_url="http://127.0.0.1", headers=A.W, cookies=dict(self.c.cookies))
        for r in (nu.get(f"/api/revue/{v['id']}/evenements"), nu.post(f"/api/revue/{v['id']}/arreter")):
            self.assertEqual(r.status_code, 403)

    def test_la_conversation_disparait_avec_la_session_ou_l_identite(self):
        self.construit()
        v, _ = self.finir(self.demarrer())
        ss = self.session().ss
        self.ok(self.c.post("/api/identity/forget"))
        self.assertNotIn("revues", ss)
        self.refuse(self.c.get(f"/api/revue/{v['id']}/evenements"), "n'existe plus")


if __name__ == "__main__":
    unittest.main()
