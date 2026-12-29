"""L'API par HTTP (TestClient, sans réseau) : cookies, barrières, fichiers, et le parcours complet avec une identité synthétique.
Lancer :  python -m unittest api.test_api"""
import os
import io
import json
import logging
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from services import test_services as T                     # d'abord : il neutralise les clés et n8n

import numpy as np
from fastapi.testclient import TestClient

from api import app as web
from delivery import Delivery
from dossier import sample
from services import identity, runtime, texts
from submitter import job as sjob

W = {"X-FundPilot": "1"}


class Page(TestClient):
    """Comme l'interface (web/src/api.ts) : demande le jeton de la session avant le premier appel qui l'exige, une seule fois de plus s'il a changé."""
    jeton = None

    def request(self, method, url, **k):
        path = str(url).split("?")[0]
        if method == "GET" and not web.STREAMS.fullmatch(path):
            return super().request(method, url, **k)
        for last in (False, True):
            self.jeton = self.jeton or super().request("GET", "/api/session/token").json()["token"]
            r = super().request(method, url, **{**k, "headers": {**(k.get("headers") or {}), "X-FundPilot-Token": self.jeton}})
            if last or r.status_code != 403 or r.json().get("code") != "jeton":
                return r
            self.jeton = None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        dlv = Delivery(out_dir=self.tmp.name + "/d")
        from storage.handoff import Handoff
        from storage.local import LocalStore
        from storage.vault import Vault
        vault = Vault(LocalStore(self.tmp.name + "/v"), 1800, self.tmp.name + "/audit.jsonl")
        h = Handoff(vault, port=0, public_host="127.0.0.1", secret_path=self.tmp.name + "/k")
        self.patches = [mock.patch.object(runtime, "get_delivery", lambda: dlv), mock.patch.object(identity, "get_handoff", lambda: h),
                        mock.patch.dict("os.environ", {"FUNDPILOT_HISTORY": self.tmp.name + "/h.jsonl", "FUNDPILOT_TRACKER": self.tmp.name + "/suivi.json",
                                                       "FUNDPILOT_SNIPPETS": self.tmp.name + "/textes.json"})]
        for p in self.patches:
            p.start()
        self.c = self.client()

    def client(self):
        return Page(web.app, base_url="http://127.0.0.1", headers=W)

    def tearDown(self):
        web.store.close()
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def session(self):
        return web.store.get(self.c.cookies["fp_sid"])[1]

    def ok(self, r):
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def ready(self, **record):
        self.c.get("/api/session")
        self.session().ss.update(T.ready_session(**record))
        return self.ok(self.c.get("/api/dossier"))


class TestBarriers(Base):
    def test_the_cookie_is_opaque_and_closed(self):
        r = self.c.get("/api/session")
        head = r.headers["set-cookie"].lower()
        for word in ("httponly", "samesite=strict"):
            self.assertIn(word, head)
        self.assertNotIn("set-cookie", self.c.get("/api/session").headers)
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_a_forged_cookie_gets_a_new_session(self):
        c = self.client()
        c.cookies.set("fp_sid", "../../etc/passwd")
        self.assertNotIn("passwd", c.get("/api/session").headers["set-cookie"])

    def test_two_visitors_do_not_share_anything(self):
        self.ready()
        self.assertTrue(self.ok(self.c.get("/api/session"))["verified"])
        self.assertFalse(self.ok(self.client().get("/api/session"))["verified"])

    def test_writing_needs_the_header_and_the_local_host(self):
        bare = TestClient(web.app, base_url="http://127.0.0.1")
        self.assertEqual(bare.post("/api/goal", json={"action": "restart"}).status_code, 403)
        self.assertEqual(TestClient(web.app, base_url="http://evil.example", headers=W).get("/api/session").status_code, 400)

    def test_a_body_over_25_mb_is_refused(self):
        r = self.c.post("/api/identity/photo/front", files={"file": ("a.jpg", b"x" * (web.MAX_BODY + 1))})
        self.assertEqual(r.status_code, 413)

    def test_an_unexpected_error_says_nothing_of_the_values(self):
        with mock.patch.object(web.programme, "view", side_effect=ValueError("secret-AB123456")), self.assertLogs("fundpilot.api", logging.ERROR) as logs:
            r = self.c.get("/api/programme")
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("AB123456", r.text + "".join(logs.output))

    def test_unknown_addresses_and_wrong_bodies(self):
        self.assertEqual(self.c.get("/api/rien").status_code, 404)
        self.assertEqual(self.c.post("/api/identity/rien").status_code, 404)
        r = self.c.post("/api/goal", json=["AB123456"])
        self.assertEqual((r.status_code, "AB123456" in r.text), (422, False))

    def test_the_built_site_never_serves_another_file(self):
        with mock.patch.object(web, "DIST", Path(self.tmp.name) / "dist"):
            (web.DIST).mkdir()
            (web.DIST / "index.html").write_text("ACCUEIL", encoding="utf-8")
            (Path(self.tmp.name) / "secret.txt").write_text("SECRET", encoding="utf-8")
            self.assertEqual(self.c.get("/dossier").text, "ACCUEIL")
            for p in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%5csecret.txt"):
                self.assertNotIn("SECRET", self.c.get(p).text)


class TestScreens(Base):
    def test_programme(self):
        v = self.ok(self.c.post("/api/programme", json={"pick": "intelaka", "values": {"age": 30}}))
        self.assertEqual(v["pick"], "intelaka")
        self.assertEqual(self.c.post("/api/programme", json={"pick": "rien"}).status_code, 400)
        self.assertEqual(self.ok(self.c.post("/api/programme/continue"))["route"], v["intro"]["name"])

    def test_goal(self):
        go = lambda **d: self.ok(self.c.post("/api/goal", json=d))
        go(action="choose", value="equipment")
        go(action="status", value="sarl")
        r = self.c.post("/api/goal", json={"action": "numbers", "cost": 10, "own": 10, "age_co": 1, "turn": 0})
        self.assertEqual(r.status_code, 400)
        self.assertIn("rien à financer", r.json()["error"])
        go(action="numbers", cost=2_000_000, own=400_000, age_co=2, turn=1_500_000)
        self.assertEqual(go(action="criterion", value="amount")["stage"], "ask")
        self.assertTrue(go(action="results")["result"]["routes"])
        go(action="continue")
        self.assertTrue(self.ok(self.c.get("/api/session"))["route"])

    def test_identity_from_the_upload_to_the_decision(self):
        jpg = identity.encode(T.np.full((60, 90, 3), 200, T.np.uint8))
        up = lambda url: self.c.post(url, files={"file": ("p.jpg", jpg, "image/jpeg")})
        self.assertEqual(self.c.post("/api/identity/phone", json={}).status_code, 400)           # pas de consentement
        self.assertTrue(self.ok(self.c.post("/api/identity/consent", json={"agree": True}))["consent"])
        self.ok(up("/api/identity/photo/front"))
        self.assertTrue(self.ok(up("/api/identity/photo/back"))["ready"])
        card = T.np.full((54, 86, 3), 200, T.np.uint8)
        f = lambda v: {"value": v, "conf": .95, "source": "box"}
        got = ({"front": card, "back": card}, {k: {"ok": True, "problems": []} for k in ("front", "back")},
               {"front": {"fields": {k: f(v) for k, v in sample.SAMPLE_IDENTITY["data"].items()}, "flags": []}, "back": {"fields": {}, "flags": [], "mrz": None}}, "")
        with mock.patch.object(identity, "read_card", return_value=got):
            v = self.ok(self.c.post("/api/identity/read"))
        self.assertEqual(self.c.get("/api/identity/image/card/front").headers["content-type"], "image/jpeg")
        self.ok(self.c.post("/api/identity/confirm", json={x["key"]: x["value"] for x in v["fields"]}))
        self.assertEqual(self.c.post("/api/identity/continue").status_code, 400)                 # pas encore vérifiée
        with mock.patch.object(identity, "compare_face", return_value=({"match": True, "score": .6, "threshold": .3, "backend": "t"}, "")):
            self.ok(up("/api/identity/face/check"))
        with mock.patch.object(identity, "check_pose", return_value=(True, .3, 0.)):
            self.ok(up("/api/identity/pose/0"))
            self.assertTrue(self.ok(up("/api/identity/pose/1"))["verified"])
        self.assertTrue(self.ok(self.c.post("/api/identity/continue"))["verified"])
        self.assertFalse(set(identity.IMAGES) & set(self.session().ss))
        self.ok(self.c.get("/api/dossier"))
        self.assertFalse(self.ok(self.c.post("/api/identity/forget"))["verified"])
        self.assertFalse(self.ok(self.c.get("/api/dossier"))["verified"])
        A, thread = runtime.get_assistant(), self.session().thread
        self.assertNotIn("BENNANI", json.dumps(A.state(thread), default=str))

    def build(self):
        self.ok(self.c.post("/api/dossier/intelaka/build", json={}))
        for _ in range(300):
            v = self.ok(self.c.get("/api/dossier"))
            if not v["desks"][0]["build"]["running"]:
                return v
            time.sleep(0.1)
        self.fail("la construction ne finit pas")

    def test_dossier_pieces_build_download_and_reset(self):
        v = self.ready()
        self.assertEqual(v["selected"], ["intelaka"])
        put = lambda name, data: self.c.post("/api/dossier/intelaka/pieces/cin_copy", files={"file": (name, data)})
        self.assertEqual(put("cin.pdf", T.PNG).status_code, 400)
        self.assertEqual(put("cin.pdf", b"%PDF" + b"0" * (10 * 1024 * 1024)).status_code, 400)
        self.assertEqual(self.ok(put("cin.pdf", T.PDF))["desks"][0]["pieces"]["provided"], 1)
        v = self.build()
        out = v["desks"][0]["out"]
        self.assertEqual((v["desks"][0]["build"]["error"], v["can_send"], out["pieces"]), ("", True, 1))
        r = self.c.get("/api/dossier/intelaka/files/" + out["files"][0])
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(r.content)))
        self.assertEqual(self.c.get("/api/dossier/intelaka/files/rien.docx").status_code, 404)
        self.assertEqual(self.ok(self.c.delete("/api/dossier/intelaka/pieces/cin_copy"))["desks"][0]["pieces"]["provided"], 0)
        self.assertEqual(len(self.ok(self.c.get("/api/portal"))["counters"]), 1)
        self.ok(self.c.post("/api/session/reset"))
        self.assertEqual(self.ok(self.c.get("/api/session")), {"route": None, "verified": False})

    def test_the_fiche_reports_what_it_did_not_understand(self):
        self.ready(phone="", jobs_to_create=None)
        v = self.ok(self.c.post("/api/dossier/intelaka/fiche", json={"phone": "0600000000", "jobs_to_create": "beaucoup"}))
        self.assertEqual((v["desks"][0]["missing"], len(v["errors"])), (1, 1))

    def test_a_locked_identity_never_builds(self):
        self.ready()
        self.session().ss["liveness"] = False
        self.assertEqual(self.c.post("/api/dossier/intelaka/build", json={"gaps": True}).status_code, 400)

    def test_the_portal_run_and_the_missing_information(self):
        self.ready()
        self.build()
        form = self.ok(self.c.get("/api/portal/intelaka"))["form"]
        job = T.FakeJob()
        good = {"portail.banque": "Caisse du Rif Démo", "entreprise.rc": "12345", "entreprise.ice": "001234567890123", "portail.tribunal_rc": "Rabat",
                "portail.date_creation": "01/02/2024"}
        with mock.patch.object(sjob, "start", return_value=job.name) as start:
            url = "/api/portal/intelaka/launch"
            self.assertEqual(self.c.post(url, json={"url": "ftp://x", "answers": good, "consent": True}).status_code, 400)
            v = self.ok(self.c.post(url, json={"url": "http://127.0.0.1:1/", "answers": {q["key"]: good.get(q["key"], "0") for q in form["questions"]}, "consent": True}))
            self.assertTrue(v["run"]["running"])
            self.assertEqual(self.c.post(url, json={"answers": good}).status_code, 400)               # déjà en cours
            miss = [{"label": "Banque partenaire choisie", "kind": "choice", "options": ["Caisse du Rif Démo"], "hint": ""},
                    {"label": "Copie de la CIN", "kind": "file", "options": [], "hint": ""}]
            job.state = {"events": [], "pending": None, "alive": False, "result": {"status": "needs_info", "missing": miss}}
            self.assertEqual(len(self.ok(self.c.get("/api/portal/intelaka"))["run"]["result"]["missing"]), 2)
            self.ok(self.c.post("/api/portal/intelaka/complete", data={"labels": "Banque partenaire choisie", "values": "Caisse du Rif Démo", "file_labels": "Copie de la CIN", "consent": "true"},
                                files={"files": ("cin.pdf", T.PDF)}))
        self.assertIn("cin_copy", start.call_args[0][6])
        self.assertTrue(job.cleaned)                            # l'exécution précédente est oubliée

    def test_nothing_sensitive_touches_the_disk_or_survives_a_refresh(self):
        import sys
        written, watching = [], [True]

        def spy(event, args):
            if watching and event == "open":
                path, mode, flags = args
                if (isinstance(mode, str) and set(mode) & set("wax+")) or (mode is None and isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR)):
                    written.append(str(path))
        self.ready()
        self.build()
        big = lambda head: head + b"\0" * (2 * 1024 * 1024)      # plus que le Mo au-delà duquel un envoi passait par un fichier temporaire
        jpg = identity.encode(np.random.default_rng(1).integers(0, 255, (1500, 2000, 3), np.uint8), 100)
        self.assertGreater(len(jpg), 1024 * 1024)
        sys.addaudithook(spy)
        try:
            self.ok(self.c.post("/api/dossier/intelaka/pieces/cin_copy", files={"file": ("cin.pdf", big(T.PDF))}))
            self.ok(self.c.post("/api/identity/consent", json={"agree": True}))
            for side in ("front", "back"):
                self.ok(self.c.post(f"/api/identity/photo/{side}", files={"file": ("x.jpg", jpg)}))
            identity.warp(jpg, "front", True)
            ss = self.session().ss
            ss["portal_ans"] = {"mdm_invest": {"portail.mre_carte": "1234567890"}}
            ss.update(T.ready_session())                       # de nouvelles photos annulaient la vérification
            v = self.ok(self.c.get("/api/dossier"))
            self.assertEqual(v["desks"][0]["pieces"]["provided"], 1)
            self.ok(self.c.post("/api/session/open"))
        finally:
            watching.clear()
        self.assertEqual([w for w in written if not w.endswith("audit.jsonl")], [])        # le journal des consentements, sans donnée personnelle
        self.assertEqual([k for k in ("pieces", "portal_ans", "uploads", "cards", "ocr", "live", "phone") if k in ss], [])
        self.assertIn("goal_profile", ss)
        self.assertTrue(ss["confirmed"])
        pack = web.runtime.get_assistant().dossier_files(self.session().thread, "intelaka")
        self.assertTrue(pack)
        self.assertEqual([n for n in pack if n.startswith("pieces/")], [])
        self.assertEqual(self.ok(self.c.get("/api/dossier"))["desks"][0]["pieces"]["provided"], 0)

    def test_help(self):
        self.ready()
        self.assertEqual(len(self.ok(self.c.get("/api/help/compare"))["programmes"]), len(texts.PROGS))
        self.assertEqual(self.ok(self.c.post("/api/help/ask", json={"question": "Quels documents pour Intelaka ?"}))["messages"][-1]["role"], "assistant")


class TestTracker(Base):
    build = TestScreens.build

    def item(self, r=None):
        items = self.ok(r or self.c.get("/api/tracker"))["applications"]
        self.assertEqual(len(items), 1)
        return items[0]

    def go(self, action, **data):
        return self.c.post(f"/api/tracker/intelaka/{action}", json=data)

    def test_from_the_draft_to_the_answer_and_it_survives_a_new_session(self):
        self.ready()
        self.assertEqual(self.item()["status"], "draft")
        self.assertEqual(self.go("answer", outcome="accepted").status_code, 400)                    # rien n'a été envoyé
        self.build()
        self.assertEqual(self.item()["status"], "dossier_ready")
        a = self.item(self.go("sent"))
        self.assertEqual((a["status"], a["has_delay"], a["overdue"]), ("sent", True, False))
        self.assertEqual(self.item(self.go("receipt", number="REC-2026/18"))["status"], "receipt_received")
        self.item(self.go("note", note="Dossier remis au guichet."))
        self.ok(self.c.post("/api/session/reset"))
        a = self.item(self.client().get("/api/tracker"))
        self.assertEqual((a["receipt_number"], a["note"]), ("REC-2026/18", "Dossier remis au guichet."))
        self.assertEqual(self.item(self.go("answer", outcome="refused"))["outcome"], "refused")

    def test_the_overdue_badge_and_the_follow_up(self):
        self.ready()
        a = self.item(self.go("sent", date="2026-01-05"))
        self.assertEqual((a["expected_response_date"], a["overdue"]), ("2026-01-26", True))
        self.assertIn("05/01/2026", a["follow_up"])

    def test_the_agent_receipt_arrives_alone_and_a_deleted_record_stays_deleted(self):
        self.ready()
        self.build()
        job = T.FakeJob({"status": "submitted", "reference": "DEMO-2026-AB123456", "verified": True, "problems": []}, alive=False)
        self.addCleanup(sjob.clean, job.name)
        self.session().ss["sub_job"] = {"intelaka": job.name}
        self.ok(self.c.get("/api/portal/intelaka"))
        a = self.item()
        self.assertEqual((a["status"], a["receipt_number"]), ("receipt_received", "DEMO-2026-AB123456"))
        self.assertTrue(a["sent_date"])
        self.assertEqual(self.ok(self.c.delete("/api/tracker/intelaka"))["applications"], [])
        self.ok(self.c.get("/api/portal/intelaka"))
        self.assertEqual(self.ok(self.c.get("/api/tracker"))["applications"], [])

    def test_identifying_data_is_refused_and_never_written(self):
        self.ready()
        self.go("sent")
        for action, data in (("note", {"note": "CIN AB123456"}), ("note", {"note": "dossier de Bennani"}), ("note", {"note": "06 00 00 00 00"}),
                             ("receipt", {"number": "AB123456"}), ("receipt", {"number": "a@b.ma"})):
            r = self.go(action, **data)
            self.assertEqual(r.status_code, 400, data)
        text = Path(os.environ["FUNDPILOT_TRACKER"]).read_text(encoding="utf-8")
        for secret in ("AB123456", "BENNANI", "Bennani", "YOUSSEF", "ATLAS", "06 00", "@"):
            self.assertNotIn(secret, text)

    def test_export_and_delete_all(self):
        self.ready()
        r = self.c.get("/api/tracker/export")
        self.assertIn("attachment", r.headers["content-disposition"])
        self.assertEqual(r.json()["applications"][0]["programme_id"], "intelaka")
        self.assertEqual(self.ok(self.c.delete("/api/tracker"))["applications"], [])
        self.assertFalse(Path(os.environ["FUNDPILOT_TRACKER"]).exists())
        self.assertEqual(self.go("note", note="x").status_code, 400)
        self.assertEqual(self.go("rien").status_code, 404)


class TestSnippets(Base):
    TEXT = "Atelier de savons artisanaux vendus aux hôtels de la région."

    def save(self, kind="project_description", **data):
        return self.c.post(f"/api/snippets/{kind}", json={"text": self.TEXT, **data})

    def test_save_reuse_export_and_delete(self):
        v = self.ready(project_summary="")
        self.assertEqual([s["text"] for s in v["snippets"]], ["", "", ""])                          # rien sans un clic
        self.assertTrue(self.ok(self.save())["saved"])
        field = next(f for g in self.ok(self.c.get("/api/dossier"))["desks"][0]["groups"] for f in g["fields"] if f["key"] == "project_summary")
        self.assertEqual((field["suggestion"], field["reused"]), (self.TEXT, True))
        v = self.ok(self.c.post("/api/dossier/intelaka/fiche", json={"project_summary": self.TEXT}))
        self.assertEqual(v["desks"][0]["reused"], ["Description du projet"])
        self.assertEqual(self.c.get("/api/snippets/export").json()["snippets"][0]["text"], self.TEXT)
        self.ok(self.save("activity_summary"))
        self.assertEqual([bool(s["text"]) for s in self.ok(self.c.delete("/api/snippets/project_description"))["snippets"]], [False, False, True])
        self.ok(self.c.delete("/api/snippets"))
        self.assertFalse(Path(os.environ["FUNDPILOT_SNIPPETS"]).exists())

    def test_a_cin_is_refused_and_a_name_needs_a_confirmation(self):
        self.ready()
        self.assertEqual(self.save(text="Projet porté par le titulaire de la CIN AB123456").status_code, 400)
        self.assertEqual(self.save("rien").status_code, 400)
        named = "Atelier de savons fondé par Youssef Bennani"
        r = self.ok(self.save(text=named))
        self.assertEqual((r["saved"], r["warnings"]), (False, ["un nom de personne"]))
        self.assertFalse(Path(os.environ["FUNDPILOT_SNIPPETS"]).exists())
        self.assertTrue(self.ok(self.save(text=named, confirm=True))["saved"])


if __name__ == "__main__":
    unittest.main()
