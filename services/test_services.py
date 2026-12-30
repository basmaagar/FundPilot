"""Les services sans interface : mêmes actions que les écrans, sur un simple dictionnaire de session.
Lancer :  python -m unittest services.test_services"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

for _k in ("GEMINI_API_KEYS", "GEMINI_API_KEY", "GOOGLE_API_KEY", "FUNDPILOT_N8N_WEBHOOK_URL", "FUNDPILOT_N8N_RECEIPT_URL", "FUNDPILOT_SMTP_HOST"):
    os.environ[_k] = ""                                     # jamais de vraie clé ni de vrai n8n dans un test
os.environ["FUNDPILOT_CV_PDF"] = "0"
_KEPT = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.update(FUNDPILOT_TRACKER=_KEPT.name + "/suivi.json", FUNDPILOT_SNIPPETS=_KEPT.name + "/textes.json",
                  FUNDPILOT_AUDIT_DB=_KEPT.name + "/journal.sqlite")      # jamais le vrai suivi ni le vrai journal de data/

from delivery import Delivery  # noqa: E402
from dossier import sample  # noqa: E402
from services import ServiceError, aide, dossier, goal, identity, portal, programme, runtime, texts  # noqa: E402
from submitter import job as sjob  # noqa: E402

PDF, PNG = b"%PDF-1.4 test", b"\x89PNG\r\n\x1a\n----"


class FakeJob:
    """Un agent dont on écrit soi-même l'état : même place que ceux de submitter.job, sans processus."""

    def __init__(self, result=None, pending=None, alive=True, events=()):
        self.state = {"events": list(events), "pending": pending, "alive": alive, "result": result}
        self.sent, self.log, self.read, self.proc = [], b"", [], mock.Mock(**{"poll.return_value": 0})
        self.name = Path(f"fundpilot_job_faux_{id(self)}")
        sjob._JOBS[str(self.name)] = self

    def send(self, message):
        self.sent.append(message)

    @property
    def cleaned(self):
        return str(self.name) not in sjob._JOBS


def ready_session(**record):
    """Une session dont l'identité (synthétique) est vérifiée et la fiche complète."""
    return {"goal_route": {"name": "Intelaka", "ids": ["intelaka"]}, "goal_profile": dict(sample.SAMPLE_PROFILE, company_age_years=2),
            "face": {"match": True}, "liveness": True, "confirmed": dict(sample.SAMPLE_IDENTITY["data"]),
            "dossiers": {"intelaka": {"doc_ids": [], "record": dict(sample.SAMPLE_RECORD, **record), "source": "interview", "skipped": []}}}


class TestLayers(unittest.TestCase):
    def test_no_service_imports_streamlit(self):
        import subprocess
        code = "import sys, services.aide, services.dossier, services.goal, services.identity, services.portal, services.programme; sys.exit('streamlit' in sys.modules)"
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent).returncode, 0)

    def test_the_labels_are_the_ones_of_the_streamlit_views(self):
        from ui import views
        for name in ("VER", "RELIAB", "DEADLINE", "VERDICT", "TAG"):
            self.assertEqual(getattr(texts, name), getattr(views, name), name)


class TestProgramme(unittest.TestCase):
    def test_every_programme_has_a_verdict_and_only_its_own_questions(self):
        for pid in texts.PROGS:
            ss = {}
            programme.choose(ss, pid)
            v = programme.view(ss)
            keys = {f["key"] for g in v["groups"] for f in g["fields"]}
            self.assertTrue(keys <= {texts.shown_key(k) for k in programme.needed_fields(ss, pid)}, pid)
            self.assertIn(v["verdict"], ("eligible", "unknown", "ineligible"))
            json.dumps(v)

    def test_an_answered_question_stays_and_counts(self):
        ss = {"prog_pick": "intelaka"}
        before = programme.view(ss)
        programme.answer(ss, {"age": 30, "sector": "tabac", "inconnu": 1, "legal_status": ""})
        after = programme.view(ss)
        self.assertEqual(ss["prog_answers"], {"age": 30} if "age" in ss["prog_asked"]["intelaka"] else {})
        self.assertEqual([f["key"] for g in before["groups"] for f in g["fields"]], [f["key"] for g in after["groups"] for f in g["fields"]])

    def test_the_verdict_is_the_engines(self):
        from kb import eligibility as elig
        ss = {"prog_pick": "intelaka", "prog_answers": {"age": 30}}
        self.assertEqual(programme.view(ss)["verdict"], elig.evaluate(texts.PROGS["intelaka"], {"age": 30})["verdict"])

    def test_an_ineligible_programme_cannot_continue(self):
        ss = {"prog_pick": "intelaka"}
        with mock.patch.object(programme.elig, "evaluate", return_value={"verdict": "ineligible"}), self.assertRaises(ServiceError):
            programme.proceed(ss)
        self.assertNotIn("goal_route", ss)

    def test_continuing_keeps_the_choice(self):
        ss = {"prog_pick": "intelaka", "prog_answers": {"age": 30}}
        programme.proceed(ss)
        self.assertEqual((ss["goal_route"]["ids"], ss["goal_profile"]), (["intelaka"], {"age": 30}))


class TestGoal(unittest.TestCase):
    def to_ask(self, ss, crit="cost"):
        goal.act(ss, "choose", {"value": "equipment"})
        goal.act(ss, "status", {"value": "sarl"})
        goal.act(ss, "numbers", {"cost": 2_000_000, "own": 400_000, "age_co": 2.0, "turn": 1_500_000})
        goal.act(ss, "criterion", {"value": crit})

    def test_the_whole_path_and_back(self):
        ss = {}
        self.to_ask(ss)
        q = goal.view(ss)["question"]
        self.assertEqual(q["text"], "Dans quel secteur l'entreprise travaille-t-elle ?")
        goal.act(ss, "results", {})
        v = goal.view(ss)
        self.assertEqual((v["stage"], v["result"]["crit"]), ("result", "cost"))
        goal.act(ss, "back", {})
        self.assertEqual(goal.view(ss)["question"]["field"], q["field"])

    def test_at_most_eight_questions_then_the_result(self):
        ss, n = {}, 0
        self.to_ask(ss)
        while (v := goal.view(ss))["stage"] == "ask":
            goal.act(ss, "answer", {"field": v["question"]["field"], "skip": True})
            n += 1
        self.assertLessEqual(n, goal.MAX_QUESTIONS)
        goal.act(ss, "continue", {})
        self.assertTrue(ss["goal_route"]["ids"] and ss["goal_profile"])

    def test_the_figures_are_checked(self):
        ss = {}
        goal.act(ss, "choose", {"value": "equipment"})
        goal.act(ss, "status", {"value": "sarl"})
        for bad in ({}, {"cost": 100, "own": 100, "age_co": 1, "turn": 0}, {"cost": 100, "own": 0}, {"cost": "beaucoup", "own": 0}, {"cost": -5, "own": 0}):
            with self.assertRaises(ServiceError):
                goal.act(ss, "numbers", bad)
        self.assertEqual(ss["w"]["stage"], "numbers")

    def test_an_answer_to_an_old_question_is_ignored(self):
        ss = {}
        self.to_ask(ss)
        goal.act(ss, "answer", {"field": "age", "value": 30})
        self.assertEqual(ss["w"]["asked"], 0)

    def test_an_action_of_another_screen_is_refused(self):
        with self.assertRaises(ServiceError):
            goal.act({}, "continue", {})

    def test_english(self):
        ss = {}
        goal.act(ss, "lang", {"value": "en"})
        self.assertEqual(goal.view(ss)["options"][0]["label"], goal.G.GOALS["creation"])

    def test_the_note_needs_the_box(self):
        ss = {}
        self.to_ask(ss)
        goal.act(ss, "results", {})
        with self.assertRaises(ServiceError), mock.patch.object(goal.dnote, "send_note") as send:
            goal.act(ss, "mail", {"to": "a@example.com", "body": "x"})
        send.assert_not_called()


class TestIdentity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        from storage.handoff import Handoff
        from storage.local import LocalStore
        from storage.vault import Vault
        self.vault = Vault(LocalStore(self.tmp.name + "/v"), 1800, self.tmp.name + "/audit.jsonl")
        h = Handoff(self.vault, "127.0.0.1", port=0, public_host="127.0.0.1", secret_path=self.tmp.name + "/k")
        self.addCleanup(h.stop)
        self.h = h
        self.p = mock.patch.object(identity, "get_handoff", lambda: h)
        self.p.start()
        self.jpg = identity.encode(np.full((60, 90, 3), 200, np.uint8))
        self.card = np.full((54, 86, 3), 200, np.uint8)

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def read(self, ss):
        f = {"value": "ALAMI", "conf": 0.5, "source": "box"}
        got = ({"front": self.card, "back": self.card}, {k: {"ok": True, "problems": []} for k in ("front", "back")},
               {"front": {"fields": {"last_name": f}, "flags": []}, "back": {"fields": {}, "flags": [], "mrz": None}}, "")
        with mock.patch.object(identity, "read_card", return_value=got):
            identity.read(ss)

    def verify(self, ss):
        identity.set_photo(ss, "front", self.jpg)
        identity.set_photo(ss, "back", self.jpg)
        self.read(ss)
        identity.confirm(ss, {"last_name": "ALAMI", "inconnu": "x"})
        with mock.patch.object(identity, "compare_face", return_value=({"match": True, "score": .6, "threshold": .3, "backend": "t"}, "")):
            identity.set_face(ss, self.jpg)
        for i in range(2):
            with mock.patch.object(identity, "check_pose", return_value=(True, .3, 0.)):
                identity.set_pose(ss, i, self.jpg)

    def test_the_phone_page_is_the_built_one_or_says_it_is_not_built(self):
        page = Path(self.tmp.name) / "telephone.html"
        with mock.patch.object(identity.storage, "get_vault", lambda: self.vault), mock.patch.object(identity.Handoff, "start", lambda h: h), \
                mock.patch.object(identity, "PHONE_PAGE", page):
            with self.assertLogs("fundpilot.phone", "WARNING") as seen:      # fichier absent : dit dans le journal et au téléphone, jamais l'ancienne page en silence
                self.assertIs(identity._handoff.__wrapped__().page, identity.NOT_BUILT)
            self.assertIn("npm --prefix web run build", seen.output[0])
            self.assertIn("Page du téléphone non construite", identity.NOT_BUILT)
            page.write_text("<h1>Vérifiée</h1>", encoding="utf-8")
            self.assertEqual(identity._handoff.__wrapped__().page, "<h1>Vérifiée</h1>")

    def test_the_full_path_gives_a_verified_identity(self):
        ss = {}
        self.verify(ss)
        v = identity.view(ss)
        self.assertTrue(v["verified"])
        self.assertEqual(v["decision"]["verdict"], "VERIFIED")
        self.assertEqual(ss["confirmed"], {"last_name": "ALAMI"})
        json.dumps(v)

    def test_an_unread_field_asks_for_a_new_photo_or_a_checked_typing(self):
        ss = {}
        identity.set_photo(ss, "front", self.jpg)
        identity.set_photo(ss, "back", self.jpg)
        self.read(ss)
        fields = {f["key"]: f for f in identity.view(ss)["fields"]}
        self.assertEqual((fields["last_name"]["read"], fields["cin_number"]["read"], fields["cin_number"]["value"]), (True, False, ""))
        for ok in ({}, {"manual_ok": False}, {"manual_ok": "true"}):
            with self.assertRaisesRegex(ServiceError, "saisis à la main : Numéro de CIN"):
                identity.confirm(ss, {"last_name": "ALAMI", "cin_number": "AB123456", **ok})
        self.assertNotIn("confirmed", ss)
        identity.confirm(ss, {"last_name": "ALAMI", "cin_number": "AB123456", "manual_ok": True})
        self.assertEqual(ss["confirmed"], {"last_name": "ALAMI", "cin_number": "AB123456"})

    def test_a_new_card_cancels_the_old_verification(self):
        ss = {}
        self.verify(ss)
        self.read(ss)
        self.assertFalse(identity.verified(ss))
        self.assertNotIn("confirmed", ss)

    def test_one_wrong_pose_is_not_enough(self):
        ss = {}
        self.verify(ss)
        with mock.patch.object(identity, "check_pose", return_value=(False, 0., 0.)):
            identity.set_pose(ss, 0, self.jpg)
        self.assertFalse(identity.verified(ss))

    def test_a_pose_needs_a_matching_face(self):
        with self.assertRaises(ServiceError):
            identity.set_pose({}, 0, self.jpg)

    def test_a_low_confidence_field_is_marked(self):
        ss = {"uploads": {"front": self.jpg, "back": self.jpg}}
        self.read(ss)
        f = identity.view(ss)["fields"][0]
        self.assertFalse(f["sure"])
        self.assertIn("VÉRIFIEZ", f["note"])

    def test_images_expire_and_the_result_stays(self):
        ss = {}
        self.verify(ss)
        identity.purge_images(ss)
        self.assertIn("uploads", ss)
        ss["img_t"] = time.time() - 1801
        identity.purge_images(ss)
        self.assertFalse(set(identity.IMAGES) & set(ss))
        self.assertTrue(identity.verified(ss))

    def test_withdrawing_the_consent_or_forgetting_removes_the_images(self):
        ss = {}
        identity.consent(ss, True)
        self.verify(ss)
        identity.consent(ss, False)
        self.assertFalse(set(identity.IMAGES) & set(ss))
        old = ss["sid"]
        identity.forget(ss)
        self.assertNotEqual(ss["sid"], old)
        self.assertFalse(identity.verified(ss))

    def test_a_file_that_is_not_an_image_is_refused(self):
        for bad in (b"", PDF, PNG):
            with self.assertRaises(ServiceError):
                identity.set_photo({}, "front", bad)

    def test_the_phone_needs_the_consent_then_its_photos_leave_the_vault(self):
        ss = {}
        with self.assertRaises(ServiceError):
            identity.phone_link(ss)
        identity.consent(ss, True)
        identity.phone_link(ss)
        for slot in ("front", "back"):
            self.vault.put_image(ss["sid"], slot, self.jpg)
        self.assertTrue(identity.view(ss)["phone"]["card_ready"])
        self.vault.put_image(ss["sid"], "selfie", self.jpg)
        v = identity.view(ss)                                 # les trois sont là : on continue tout seul
        self.assertTrue(v["phone"]["taken"] and v["phone_selfie"] and v["ready"])
        self.assertEqual(self.vault.received(ss["sid"]), [])


class TestDossier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.dlv = Delivery(out_dir=cls.tmp.name)
        with mock.patch.object(runtime, "get_delivery", lambda: cls.dlv):
            cls.A = runtime.get_assistant()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def open(self, ss, thread=None):
        state = dossier.sync(ss, self.A, thread or self.id())
        dossier.merge_selection(ss, state, dossier.programme_ids(state.get("profile", {})))
        return state

    def desk(self, ss, state):
        return dossier.Desk(ss, state, "intelaka")

    def test_the_route_the_answers_and_the_card_arrive_without_retyping(self):
        ss = ready_session()
        state = self.open(ss)
        self.assertEqual(ss["sel_programs"], ["intelaka"])
        self.assertEqual(state["profile"]["sex"], "M")
        self.assertEqual(state["profile"]["age"], 31)          # déjà connu : la carte ne le remplace pas

    def test_a_programme_removed_is_not_put_back(self):
        ss = ready_session()
        state = self.open(ss)
        dossier.set_programmes(ss, state, [])
        self.open(ss)
        self.assertEqual(ss["sel_programs"], [])

    def test_all_missing_fields_are_asked_at_once(self):
        ss = ready_session(competitors="", phone="")
        d = self.desk(ss, self.open(ss))
        v = dossier.desk_view(d, False)
        self.assertEqual({f["key"] for g in v["groups"] for f in g["fields"]}, {"competitors", "phone"})
        with self.assertRaises(ServiceError):
            dossier.build_job(d)
        self.assertEqual(dossier.fill(d, {"competitors": "Deux ateliers voisins", "phone": "0600000000", "revenue_year1_mad": "1"}), [])
        self.assertEqual(ss["dossiers"]["intelaka"]["record"]["revenue_year1_mad"], sample.SAMPLE_RECORD["revenue_year1_mad"])
        dossier.build_job(d)

    def test_the_balance_and_the_cv(self):
        ss = ready_session(own_contribution_mad=1000)
        d = self.desk(ss, self.open(ss))
        dossier.balance(d, "own_contribution_mad")
        self.assertEqual(dossier.desk_view(d, False)["balance"], [])
        dossier.set_cv(d, {"experiences": "2019-2025 | Chef d'atelier | Menuiserie Atlas | Planning ; Qualité", "skills": "Gestion, Qualité"})
        self.assertEqual(d.dos.record["cv"]["experiences"][0]["missions"], ["Planning", "Qualité"])
        self.assertIn("Chef d'atelier", d.dos.record["education_experience"])

    def test_no_build_without_a_verified_identity(self):
        ss = ready_session()
        ss["liveness"] = False
        with self.assertRaises(ServiceError):
            dossier.build_job(self.desk(ss, self.open(ss)))

    def test_pieces_are_checked_and_never_block(self):
        ss = ready_session()
        d = self.desk(ss, self.open(ss))
        with self.assertRaises(ServiceError):
            dossier.add_piece(d, "cin_copy", "cin.pdf", PNG)
        with self.assertRaises(ServiceError):
            dossier.add_piece(d, "inconnue", "a.pdf", PDF)
        dossier.build_job(d)                                    # aucune pièce : la construction reste possible
        dossier.add_piece(d, "cin_copy", "cin.pdf", PDF)
        self.assertEqual(dossier.desk_view(d, False)["pieces"]["provided"], 1)

    def test_specimens_only_in_demo_mode_and_never_a_cin(self):
        ss = ready_session()
        d = self.desk(ss, self.open(ss))
        with mock.patch.dict(os.environ, {"FUNDPILOT_DEMO": ""}), self.assertRaises(ServiceError):
            dossier.add_specimens(d)
        with mock.patch.dict(os.environ, {"FUNDPILOT_DEMO": "1"}):
            dossier.add_specimens(d)
        self.assertTrue(d.held)
        self.assertNotIn("cin_copy", d.held)

    def test_changing_the_documents_keeps_the_answers(self):
        ss = ready_session()
        state = self.open(ss)
        dossier.set_documents(ss, state, "intelaka", ["business_plan"])
        d = self.desk(ss, state)
        self.assertEqual((d.chosen, d.dos.record["company_name"]), (["business_plan"], sample.SAMPLE_RECORD["company_name"]))
        self.assertIsNone(dossier.desk_view(d, False)["cv"])

    # ---- envoi
    def built(self):
        ss = ready_session()
        state = self.open(ss)
        d = self.desk(ss, state)
        ss["dossier_out"] = {"intelaka": dossier.build_job(d)(None, None)}
        return ss, state, portal.Counter(ss, state, "intelaka")

    def test_everything_is_asked_before_the_launch(self):
        ss, state, c = self.built()
        v = portal.counter_view(c, self.dlv, False)
        self.assertIn("portail.banque", {q["key"] for q in v["form"]["questions"]})
        answers = {q["key"]: "" for q in v["form"]["questions"]}
        with mock.patch.object(sjob, "start") as start, self.assertRaises(ServiceError):
            portal.start(c, "", "", answers, True)
        start.assert_not_called()

    def test_a_chosen_status_brings_its_questions_before_any_launch(self):
        ss, state, _ = self.built()
        state["profile"].pop("legal_status")
        key, c = "entreprise.statut_juridique", portal.Counter(ss, state, "intelaka")
        form = lambda: {q["key"]: q for q in portal.counter_view(c, self.dlv, False)["form"]["questions"]}
        self.assertTrue(form()[key]["blank"])
        base = {"portail.banque": "Caisse du Rif Démo", "entreprise.effectif": "0"}
        with mock.patch.object(sjob, "start", return_value=Path(self.tmp.name)) as start:
            with self.assertRaises(ServiceError):
                portal.start(c, "", "", base, True)
            self.assertFalse(portal.start(c, "", "", {**base, key: "SARL ou SARL AU immatriculée"}, True))
            start.assert_not_called()
            self.assertIn("entreprise.rc", form())
            with self.assertRaises(ServiceError):            # les nouvelles questions sont obligatoires
                portal.start(c, "", "", {**base, key: "SARL ou SARL AU immatriculée"}, True)
            self.assertTrue(portal.start(c, "", "", {**base, key: "Société en cours de création", "entreprise.rc": ""}, True))      # un autre choix ne les demande plus
        self.assertEqual(start.call_args[1]["answers"][key], "Société en cours de création")

    def test_the_launch_passes_the_answers_the_pieces_and_no_question_channel(self):
        ss, state, c = self.built()
        c.held["cin_copy"] = ("cin.pdf", PDF)
        good = {"portail.banque": "Caisse du Rif Démo", "entreprise.rc": "12345", "entreprise.ice": "001234567890123", "portail.tribunal_rc": "Rabat",
                "portail.date_creation": "01/02/2024"}
        with mock.patch.object(sjob, "start", return_value=Path(self.tmp.name)) as start:
            portal.start(c, "http://127.0.0.1:1/index.html", "", {q["key"]: good.get(q["key"], "0") for q in c.questions()}, True)
        args, kw = start.call_args
        self.assertEqual((args[2], kw["consent"], kw["answers"]["portail.banque"]), ("auto", True, "Caisse du Rif Démo"))
        self.assertIn("cin_copy", args[6])
        self.assertFalse(kw.get("interactive"))

    def stopped(self, result, pending=None, alive=False):
        ss, state, c = self.built()
        job = FakeJob(result, pending, alive, [{"i": 1, "tool": "fill", "ok": True, "label": "Nom", "source": ["identite.nom"]}])
        self.addCleanup(sjob.clean, job.name)
        ss["sub_job"] = {"intelaka": job.name}
        return ss, portal.Counter(ss, state, "intelaka"), job

    def test_a_stopped_run_says_what_is_missing_and_restarts_once_complete(self):
        miss = [{"label": "Banque partenaire choisie", "kind": "choice", "options": ["Caisse du Rif Démo"], "hint": ""},
                {"label": "Copie de la CIN", "kind": "file", "options": [], "hint": ""}]
        ss, c, _ = self.stopped({"status": "needs_info", "summary": "", "missing": miss})
        self.assertEqual(portal.counter_view(c, self.dlv, False)["run"]["result"]["status"], "needs_info")
        with mock.patch.object(sjob, "start", return_value=Path(self.tmp.name)) as start:
            with self.assertRaises(ServiceError):
                portal.complete(c, {"Banque partenaire choisie": ""}, {}, None)
            start.assert_not_called()
            portal.complete(c, {"Banque partenaire choisie": "Caisse du Rif Démo"}, {"Copie de la CIN": ("cin.pdf", PDF)}, None)
        self.assertEqual(ss["portal_ans"]["intelaka"]["portail.banque"], "Caisse du Rif Démo")
        self.assertIn("cin_copy", start.call_args[0][6])

    def test_only_an_expected_approval_is_passed_on(self):
        _, c, job = self.stopped(None, {"type": "approve", "summary": "Montant : 250000"}, True)
        self.assertEqual(portal.counter_view(c, self.dlv, False)["run"]["pending"]["type"], "approve")
        portal.approve(c, "oui")                                # tout sauf True est un refus
        self.assertEqual(job.sent, [{"value": False}])
        _, c, _ = self.stopped(None, None, True)
        with self.assertRaises(ServiceError):
            portal.approve(c, True)

    def test_a_refresh_forgets_pieces_and_answers_and_stops_an_unapproved_agent(self):
        def private(ss):
            ss["pieces"], ss["portal_ans"], ss["portal_consent"] = {"intelaka": {"cin_copy": ("cin.pdf", PDF)}}, {"mdm_invest": {"portail.mre_carte": "12345678"}}, {"intelaka": True}
        waiting = {"type": "approve", "summary": "CIN AB123456"}
        ss, c, job = self.stopped(None, waiting, True)
        private(ss)
        portal.forget_private(ss)
        self.assertTrue(job.cleaned)
        self.assertEqual([k for k in ("pieces", "portal_ans", "portal_consent", "sub_ctx") if k in ss] + list(ss["sub_job"]), [])
        self.assertIn("goal_profile", ss)                    # les réponses de l'objectif restent
        self.assertIn("intelaka", ss["dossier_out"])
        ss, c, job = self.stopped(None, waiting, True)       # approuvé : l'envoi est en cours, on garde le récépissé
        portal.approve(c, True)
        job.state = {**job.state, "pending": None}
        portal.forget_private(ss)
        self.assertFalse(job.cleaned)
        ss, c, job = self.stopped({"status": "needs_info", "missing": []})
        portal.forget_private(ss)
        self.assertTrue(job.cleaned)

    def test_agents_left_by_a_refresh_of_streamlit_are_stopped(self):
        busy, waiting, kept = FakeJob(), FakeJob(pending={"type": "approve", "summary": ""}), FakeJob(pending={"type": "approve", "summary": ""})
        for j in (busy, waiting, kept):
            self.addCleanup(sjob.clean, j.name)
        with mock.patch.dict(portal._STARTED, {"s1": [busy.name, waiting.name, kept.name]}):
            ss = {"sid": "s1", "sub_job": {"intelaka": kept.name}}
            portal.forget_orphans(ss)
            self.assertEqual([busy.cleaned, waiting.cleaned, kept.cleaned], [False, True, False])
            busy.state = {**busy.state, "result": {"status": "submitted"}}
            portal.forget_orphans(ss)
            self.assertEqual([busy.cleaned, kept.cleaned], [True, False])

    def test_a_receipt_is_written_once_in_the_history(self):
        with mock.patch.dict(os.environ, {"FUNDPILOT_HISTORY": self.tmp.name + "/h.jsonl"}):
            _, c, _ = self.stopped({"status": "submitted", "reference": "DEMO-1", "verified": True, "problems": []})
            for _ in range(2):
                v = portal.counter_view(c, self.dlv, False)
            self.assertEqual([h["reference"] for h in v["history"]], ["DEMO-1"])
            self.assertEqual(len(Path(self.tmp.name + "/h.jsonl").read_text().splitlines()), 1)

    def test_the_help_panels(self):
        ss = ready_session()
        state = self.open(ss)
        self.assertEqual(sum(aide.compare(state["profile"])["counts"].values()), len(texts.PROGS))
        self.assertEqual(aide.settings(self.A, runtime.get_retriever())["keys"], 0)
        aide.ask(self.A, self.id(), "Quels documents faut-il pour Intelaka ?")
        self.assertEqual(aide.messages(self.A.state(self.id()))[-1]["role"], "assistant")


if __name__ == "__main__":
    unittest.main()
