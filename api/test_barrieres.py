"""Barrières de l'API locale : hôte, origine, CORS, jeton de session, adresse d'écoute.
Lancer :  python -m unittest api.test_barrieres"""
import os
import runpy
import unittest
from unittest import mock

from api.test_api import Base, W, web

from fastapi.testclient import TestClient

ICI = "http://127.0.0.1"


def routes():
    """Toutes les routes déclarées : (méthode, chemin avec des valeurs d'exemple). Une route ajoutée demain est vérifiée sans y penser."""
    exemple = {"action": "read", "side": "front", "i": "0", "kind": "card", "pid": "intelaka", "rid": "revue-inconnue", "piece": "cin_copy", "name": "x.docx", "rest": "rien", "path": "dossier"}
    out = []

    def voir(liste):
        for r in liste:
            if getattr(r, "original_router", None):              # certaines versions de FastAPI gardent le routeur inclus tel quel
                voir(r.original_router.routes)
            elif getattr(r, "methods", None):
                chemin = r.path
                for k, v in exemple.items():
                    chemin = chemin.replace("{%s:path}" % k, v).replace("{%s}" % k, v)
                out.extend((m, chemin) for m in r.methods - {"HEAD", "OPTIONS"})
    voir(web.app.routes)
    return out


class TestBarrieres(Base):
    def setUp(self):
        super().setUp()
        self.c.get("/api/session")
        self.jeton = self.c.get("/api/session/token").json()["token"]
        self.nu = TestClient(web.app, base_url=ICI, headers=W, cookies={"fp_sid": self.c.cookies["fp_sid"]})     # la bonne session, sans le jeton

    def tout(self, **k):
        return {**W, "X-FundPilot-Token": self.jeton, **k}

    def test_la_liste_des_routes_est_complete(self):
        r = routes()
        self.assertGreater(len(r), 45)
        for attendue in (("POST", "/api/identity/photo/front"), ("GET", "/api/portal/intelaka"), ("DELETE", "/api/tracker"), ("GET", "/dossier")):
            self.assertIn(attendue, r)
        self.assertFalse([p for _, p in r if "{" in p])

    def test_une_autre_origine_est_refusee_partout(self):
        for m, p in routes():
            for origine in ("https://evil.example", "http://127.0.0.1:9999", "http://localhost", "null", "http://127.0.0.1.evil.example"):
                r = self.nu.request(m, p, headers=self.tout(Origin=origine))
                self.assertEqual(r.status_code, 403, (m, p, origine))
                self.assertFalse([h for h in r.headers if h.lower().startswith("access-control")])

    def test_un_hote_inattendu_est_refuse_partout(self):
        for m, p in routes():
            for hote in ("evil.example", "evil.example:8000", "127.0.0.1.evil.example", "192.168.1.20:8000", "0.0.0.0:8000", ""):
                self.assertEqual(self.nu.request(m, p, headers=self.tout(Host=hote)).status_code, 400, (m, p, hote))

    def test_sans_jeton_aucune_ecriture_ni_flux(self):
        vus = 0
        for m, p in routes():
            if m == "GET" and not web.STREAMS.fullmatch(p):
                continue
            vus += 1
            for tete in ({}, {"X-FundPilot-Token": ""}, {"X-FundPilot-Token": "x" * 43}, {"X-FundPilot-Token": "é".encode("latin-1")}):
                r = self.nu.request(m, p, headers=tete)
                self.assertEqual((r.status_code, r.json().get("code")), (403, "jeton"), (m, p, tete))
        self.assertGreater(vus, 25)
        for p in ("/api/portal", "/api/portal/intelaka", "/api/identity/live/frame"):
            self.assertEqual(self.nu.get(p).status_code, 403)

    def test_le_jeton_d_une_session_ne_vaut_pas_pour_une_autre(self):
        autre = self.client()
        autre.get("/api/session")
        r = self.nu.post("/api/goal", json={"action": "restart"}, headers={"X-FundPilot-Token": autre.get("/api/session/token").json()["token"]})
        self.assertEqual(r.status_code, 403)
        sans_cookie = TestClient(web.app, base_url=ICI, headers=self.tout())
        self.assertEqual(sans_cookie.post("/api/goal", json={"action": "restart"}).status_code, 403)
        self.assertNotIn("set-cookie", sans_cookie.post("/api/goal", json={}).headers)

    def test_le_jeton_change_avec_la_session_et_ne_sort_que_par_sa_route(self):
        self.assertEqual(self.ok(self.nu.post("/api/session/reset", headers=self.tout())), {"route": None, "verified": False})
        r = self.c.get("/api/session/token")
        self.assertNotEqual(r.json()["token"], self.jeton)
        self.assertGreaterEqual(len(self.jeton), 43)
        self.assertNotIn(r.json()["token"], str(r.headers))
        self.assertNotIn(r.json()["token"], self.c.get("/api/session").text)

    def test_une_page_d_un_autre_port_local_ne_lit_rien(self):
        """« localhost » est le même site pour un cookie SameSite, quel que soit le port : c'est Sec-Fetch-Site qui l'arrête."""
        for site in ("cross-site", "same-site"):
            for p in ("/api/session", "/api/session/token", "/api/identity/image/card/front"):
                self.assertEqual(self.nu.get(p, headers={"Sec-Fetch-Site": site}).status_code, 403)
        self.assertNotEqual(self.nu.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)      # un lien vers l'application marche

    def test_l_interface_elle_meme_passe(self):
        for base in ("http://127.0.0.1:8000", "http://localhost:8000"):
            c = TestClient(web.app, base_url=base, headers={**W, "Origin": base, "Sec-Fetch-Site": "same-origin"})
            t = c.get("/api/session/token").json()["token"]
            self.assertEqual(c.post("/api/session/open", headers={"X-FundPilot-Token": t}).status_code, 200)

    def test_cors_ferme_et_origine_de_developpement_sur_demande(self):
        pre = {"Origin": "https://evil.example", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-fundpilot"}
        r = self.nu.options("/api/goal", headers=pre)
        self.assertEqual(r.status_code, 403)
        self.assertFalse([h for h in r.headers if h.lower().startswith("access-control")])
        vite = "http://127.0.0.1:5173"
        self.assertEqual(self.nu.get("/api/session", headers={"Origin": vite}).status_code, 403)
        for reglage, attendu in ((vite, 200), ("*", 403), ("https://evil.example", 403), ("http://127.0.0.1:5174", 403)):
            with mock.patch.dict(os.environ, {"FUNDPILOT_UI_ORIGIN": reglage}):
                self.assertEqual(self.nu.get("/api/session", headers={"Origin": vite}).status_code, attendu, reglage)
        with mock.patch.dict(os.environ, {"FUNDPILOT_UI_ORIGIN": "https://evil.example"}):      # une origine non locale n'est jamais admise
            self.assertEqual(self.nu.get("/api/session", headers={"Origin": "https://evil.example"}).status_code, 403)

    def test_l_api_n_ecoute_que_cet_ordinateur(self):
        with mock.patch("uvicorn.run") as run, mock.patch("builtins.print"), mock.patch.dict(os.environ, {"FUNDPILOT_API_HOST": "0.0.0.0", "HOST": "0.0.0.0", "UVICORN_HOST": "0.0.0.0"}):
            runpy.run_module("api", run_name="__main__")
        self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
