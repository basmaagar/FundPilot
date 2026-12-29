"""The two ways in (home -> programme or goal) and the gate before the dossier: home page, programme page (questions, verdict, hand-off),
identity page entry, and the dossier button that stays locked until the identity is verified.
Run: python -m unittest ui.test_flow"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

os.environ.setdefault("FUNDPILOT_CV_PDF", "0")                 # no Chromium launch at every build in these tests (dossier.test_cv covers the PDF)
ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "pages"


def page(name, timeout=90):
    return AppTest.from_file(str(ROOT / name if name == "app.py" else PAGES / name), default_timeout=timeout)


def ok(case, at):
    case.assertFalse(at.exception, [e.value for e in at.exception])


class TestFlow(unittest.TestCase):
    def setUp(self):                                            # no real .env, n8n or delivery server in a test
        from delivery import Delivery
        from ui import services
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        for k in [k for k in os.environ if k.startswith(("FUNDPILOT_N8N", "FUNDPILOT_DELIVERY"))]:
            del os.environ[k]
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.services, self.old = services, services.get_delivery
        dlv = Delivery(out_dir=self.tmp.name)
        services.get_delivery = lambda: dlv

    def tearDown(self):
        self.services.get_delivery = self.old
        self.env.stop()
        self.tmp.cleanup()

    def test_home_offers_the_two_ways_in(self):
        at = page("app.py").run()
        ok(self, at)
        labels = [b.label for b in at.button]
        self.assertIn("Choisir un programme", labels)
        self.assertIn("Trouver la meilleure piste", labels)
        self.assertFalse(any(b.label in ("Reprendre", "Vérifier mon identité") for b in at.button))

    def test_home_offers_to_resume_a_dossier_in_progress(self):
        at = page("app.py")
        at.session_state["goal_route"] = {"name": "Intelaka", "ids": ["intelaka"]}
        at.run()
        ok(self, at)
        self.assertTrue(any(b.label == "Vérifier mon identité" for b in at.button))        # identity not verified yet
        at.session_state["face"], at.session_state["liveness"] = {"match": True}, True
        at.run()
        self.assertTrue(any(b.label == "Reprendre" for b in at.button))

    def test_every_programme_page_shows_a_verdict(self):
        from kb import eligibility as elig
        at = page("1_Programme.py").run()
        ok(self, at)
        ids = [p["id"] for p in elig.load_kb()["programs"]]
        self.assertEqual(at.selectbox(key="prog_pick").options.__len__(), len(ids))
        for pid in ids:
            at.selectbox(key="prog_pick").set_value(pid).run()
            ok(self, at)
            self.assertTrue(any(m.value.startswith("### Verdict") for m in at.markdown), pid)

    def test_only_the_questions_the_rules_need_are_asked(self):
        from kb import eligibility as elig
        prog = {p["id"]: p for p in elig.load_kb()["programs"]}["intelaka"]
        needed = {n for it in elig.evaluate(prog, {})["unknown"] for n in it.get("needs", [])}
        self.assertTrue(needed)
        at = page("1_Programme.py").run()
        self.assertLessEqual(len(at.selectbox) + len(at.number_input) + len(at.multiselect), len(needed) + 1)   # + the programme picker

    def test_an_answered_question_stays_on_screen(self):
        from kb import eligibility as elig
        prog = {p["id"]: p for p in elig.load_kb()["programs"]}["intelaka"]
        needed = [n for it in elig.evaluate(prog, {})["unknown"] for n in it.get("needs", [])]
        at = page("1_Programme.py").run()
        before = len(at.selectbox) + len(at.number_input) + len(at.multiselect)
        for i in range(4):                                   # answer widgets one after another
            ws = list(at.number_input) + [w for w in at.selectbox if w.key != "prog_pick"]
            if i >= len(ws):
                break
            w = ws[i]
            (w.set_value(30) if hasattr(w, "min") and w.value is None else w.select(w.options[1])).run()
            ok(self, at)
            self.assertEqual(len(at.selectbox) + len(at.number_input) + len(at.multiselect), before, "a field disappeared after being answered")
        self.assertGreater(at.get("progress")[0].value, 0)       # the counter moved

    def test_continuing_hands_the_choice_to_the_identity_step(self):
        at = page("1_Programme.py").run()
        btn = [b for b in at.button if b.key == "prog_continue"]
        if not btn:
            self.skipTest("the first programme has no dossier templates")
        try:
            btn[0].click().run()
        except Exception:                                      # AppTest cannot follow switch_page in every Streamlit version
            pass
        route = at.session_state["goal_route"]
        self.assertEqual(route["ids"], ["intelaka"])
        self.assertIn("goal_profile", at.session_state)

    def test_an_ineligible_programme_cannot_continue(self):
        from kb import eligibility as elig
        kb = elig.load_kb()
        found = None
        for prog in kb["programs"]:
            for cand in ({"age": 80}, {"company_age_years": 40}, {"legal_status": "ngo"}, {"sector": "tobacco"}):
                if elig.evaluate(prog, cand)["verdict"] == "ineligible":
                    found = (prog["id"], cand)
                    break
            if found:
                break
        if not found:
            self.skipTest("no candidate profile makes a programme ineligible")
        at = page("1_Programme.py")
        at.session_state["prog_pick"], at.session_state["prog_answers"] = found[0], dict(found[1])
        at.run()
        ok(self, at)
        self.assertFalse(any(b.key == "prog_continue" for b in at.button))
        self.assertTrue(any("ne remplissez pas" in w.value for w in at.warning))

    def test_the_dossier_stays_locked_until_the_identity_is_verified(self):
        at = page("2_Assistant.py")
        at.session_state["goal_route"] = {"name": "Intelaka", "ids": ["intelaka"]}
        at.run()
        ok(self, at)
        self.assertTrue(any(b.key == "to_identity" for b in at.button))
        build = [b for b in at.button if b.key and b.key.startswith("build_")]
        self.assertTrue(build)
        self.assertTrue(all(b.disabled for b in build))

    def _dossier_page(self, record):
        from dossier import sample
        at = page("2_Assistant.py", timeout=120)
        at.session_state["goal_route"] = {"name": "Intelaka", "ids": ["intelaka"]}
        at.session_state["sel_programs"] = ["intelaka"]
        at.session_state["face"], at.session_state["liveness"] = {"match": True}, True
        at.session_state["confirmed"] = sample.SAMPLE_IDENTITY["data"]
        at.session_state["dossiers"] = {"intelaka": {"doc_ids": ["business_plan", "financing_plan", "financial_forecasts", "cv_promoters"],
                                                     "record": record, "source": "interview", "skipped": []}}
        at.session_state["goal_profile"] = dict(sample.SAMPLE_PROFILE)
        at.session_state["dossier_chosen"] = {"intelaka": ["business_plan", "financing_plan", "financial_forecasts", "cv_promoters"]}
        return at

    def test_all_missing_information_is_asked_at_once_and_the_build_waits_for_it(self):
        from dossier import fields as F, sample
        rec = {k: v for k, v in sample.SAMPLE_RECORD.items() if k not in ("competitors", "marketing_plan", "phone", "revenue_year1_mad")}
        at = self._dossier_page(rec).run()
        ok(self, at)
        form = [t for t in list(at.text_area) + list(at.text_input) if str(t.key).startswith("fi_intelaka_")]
        asked = {str(t.key)[len("fi_intelaka_"):].rsplit("_", 1)[0] for t in form}
        self.assertEqual(asked, {"competitors", "marketing_plan", "phone", "revenue_year1_mad"})
        build = [b for b in at.button if b.key == "build_intelaka"][0]
        self.assertTrue(build.disabled)

    def test_a_complete_record_asks_nothing_and_unlocks_the_build(self):
        from dossier import sample
        at = self._dossier_page(dict(sample.SAMPLE_RECORD))
        at.run()
        ok(self, at)
        self.assertFalse([t for t in list(at.text_area) + list(at.text_input) if str(t.key).startswith("fi_intelaka_")])
        self.assertFalse([b for b in at.button if b.key == "build_intelaka"][0].disabled)

    def test_an_unbalanced_plan_offers_both_corrections(self):
        from dossier import sample
        at = self._dossier_page(dict(sample.SAMPLE_RECORD, own_contribution_mad=1000)).run()
        ok(self, at)
        keys = {b.key for b in at.button}
        self.assertIn("bal_intelaka_own_contribution_mad", keys)
        self.assertIn("bal_intelaka_amount_requested_mad", keys)
        [b for b in at.button if b.key == "bal_intelaka_own_contribution_mad"][0].click().run()
        ok(self, at)
        self.assertNotIn("bal_intelaka_own_contribution_mad", {b.key for b in at.button})

    def test_building_with_a_full_record_leaves_no_gap_mark(self):
        import io, zipfile
        from dossier import sample
        at = self._dossier_page(dict(sample.SAMPLE_RECORD))
        at.run()
        [b for b in at.button if b.key == "build_intelaka"][0].click().run()
        ok(self, at)
        out = at.session_state["dossier_out"]["intelaka"]
        for name, data in out["files"].items():
            if not name.endswith(".docx"):                       # le CV existe aussi en PDF quand Chromium est là
                continue
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml").decode("utf-8")
            if name != "Rapport_de_preparation.docx":
                self.assertNotIn("compléter :", xml, name)

    def test_the_cv_form_saves_a_structured_cv_and_keeps_the_text_in_step(self):
        from dossier import sample
        at = self._dossier_page(dict(sample.SAMPLE_RECORD)).run()
        ok(self, at)
        keys = {str(t.key) for t in at.text_area}
        for k in ("cve_intelaka_0", "cvd_intelaka_0", "cvs_intelaka_0", "cvl_intelaka_0", "cvt_intelaka_0", "cva_intelaka_0", "cvp_intelaka_0"):
            self.assertIn(k, keys)
        [t for t in at.text_area if t.key == "cve_intelaka_0"][0].set_value("2019-2025 | Chef d'atelier | Menuiserie Atlas | Planning ; Qualité")
        [t for t in at.text_area if t.key == "cvs_intelaka_0"][0].set_value("Gestion, Qualité, Achats")
        [b for b in at.button if "Enregistrer le CV" in str(b.label)][0].click().run()
        ok(self, at)
        rec = at.session_state["dossiers"]["intelaka"]["record"]
        self.assertEqual(rec["cv"]["experiences"][0]["missions"], ["Planning", "Qualité"])
        self.assertEqual(rec["cv"]["skills"], ["Gestion", "Qualité", "Achats"])
        self.assertIn("Chef d'atelier", rec["education_experience"])

    def _built(self):
        from dossier import sample
        at = self._dossier_page(dict(sample.SAMPLE_RECORD))
        at.run()
        [b for b in at.button if b.key == "build_intelaka"][0].click().run()
        ok(self, at)
        at.session_state["stage_asst"] = "send"
        at.run()
        ok(self, at)
        return at

    def test_the_portal_form_asks_everything_before_the_launch_and_has_no_policy_switch(self):
        at = self._built()
        keys = {str(w.key) for w in list(at.selectbox) + list(at.text_input) + list(at.checkbox) + list(at.radio)}
        self.assertIn("pa_intelaka_portail.banque", keys)             # the partner bank: the portal's own choice
        self.assertIn("pc_intelaka", keys)                            # the consent for the declarations
        self.assertFalse([k for k in keys if k.startswith("ppol_")])  # one policy: the model when a key exists, else the rules

    def test_launch_passes_the_answers_and_the_consent_and_never_a_question_channel(self):
        from submitter import job
        at = self._built()
        [w for w in at.selectbox if w.key == "pa_intelaka_portail.banque"][0].select("Caisse du Rif Démo")
        [w for w in at.checkbox if w.key == "pc_intelaka"][0].check()
        with mock.patch.object(job, "start", return_value=Path(self.tmp.name)) as start:
            [b for b in at.button if "Lancer l'agent" in str(b.label)][0].click().run()
        ok(self, at)
        args, kw = start.call_args
        self.assertEqual(args[2], "auto")
        self.assertEqual(kw["answers"], {"portail.banque": "Caisse du Rif Démo"})
        self.assertTrue(kw["consent"])
        self.assertFalse(kw.get("interactive"))

    def test_a_stopped_run_shows_what_is_missing_and_nothing_was_sent(self):
        import json
        at = self._built()
        (Path(self.tmp.name) / "state.json").write_text(json.dumps({"events": [{"i": 1, "tool": "fill", "ok": True, "label": "Nom", "source": ["identite.nom"]}], "pending": None, "alive": False,
            "result": {"status": "needs_info", "summary": "Il manque : Banque partenaire choisie", "reference": None, "missing": [
                {"label": "Banque partenaire choisie", "kind": "choice", "options": ["Banque Atlas Démo", "Caisse du Rif Démo"], "hint": "", "page": "Projet"}]}}), encoding="utf-8")
        at.session_state["sub_job"] = {"intelaka": Path(self.tmp.name)}
        at.run()
        ok(self, at)
        self.assertTrue(any("AVANT l'envoi" in str(w.value) for w in at.warning))
        self.assertIn("ms_intelaka_0", {str(w.key) for w in at.selectbox})

    def test_the_review_hides_the_values_and_the_stop_button_is_always_there(self):
        import json
        from submitter import job
        at = self._built()
        liste = [{"page": "Identité", "nature": "champ", "libelle": "Numéro de CIN", "valeur": "AB123456", "cache": False},
                 {"page": "Pièces", "nature": "piece", "libelle": "Copie de la CIN", "valeur": "P02_cin.pdf", "cache": False, "taille": 2048}]
        (Path(self.tmp.name) / "state.json").write_text(json.dumps({"events": [], "alive": True, "result": None, "pending": {"type": "approve", "summary": "CIN AB123456",
            "transmis": {"liste": liste, "ecarts": [], "recapitulatif": True, "empreinte": "e" * 32}}}), encoding="utf-8")
        at.session_state["sub_job"] = {"intelaka": Path(self.tmp.name)}
        at.run()
        ok(self, at)
        page = lambda: at.dataframe[-1].value.to_string() + " ".join(t.value for t in at.text)
        self.assertIn("P02_cin.pdf (2048 octets)", page())
        self.assertNotIn("AB123456", page())
        [c for c in at.checkbox if str(c.key).startswith("voir_intelaka")][0].check().run()
        self.assertIn("AB123456", page())
        self.assertEqual(len([b for b in at.button if b.label == "Arrêter"]), 2)      # dans la page et dans la barre latérale
        with mock.patch.object(job, "arreter", return_value={"status": "arrete"}) as arreter:
            [b for b in at.sidebar.button if b.label == "Arrêter"][0].click().run()
        arreter.assert_called_once_with(Path(self.tmp.name))

    def test_the_cv_form_is_absent_when_the_cv_is_not_chosen(self):
        from dossier import sample
        at = self._dossier_page(dict(sample.SAMPLE_RECORD))
        at.run()
        at.multiselect(key="docs_intelaka").set_value(["business_plan"]).run()
        ok(self, at)
        self.assertFalse([t for t in at.text_area if str(t.key).startswith("cve_")])

    def _old_company(self, record=None):
        from dossier import sample
        at = self._dossier_page(dict(record or sample.SAMPLE_RECORD))
        at.session_state["goal_profile"] = dict(sample.SAMPLE_PROFILE, company_age_years=2)
        return at

    def test_the_pieces_panel_lists_every_piece_and_starts_empty(self):
        at = self._old_company().run()
        ok(self, at)
        ups = [u for u in at.file_uploader if str(u.key).startswith("pup_intelaka_")]
        self.assertGreaterEqual(len(ups), 10)
        self.assertTrue(any("0 pièce(s) sur" in str(getattr(p, "text", "")) or p.value == 0 for p in at.get("progress")))
        self.assertFalse([b for b in at.button if b.key == "build_intelaka"][0].disabled)         # missing pieces never lock the build

    def test_uploading_a_piece_shows_it_and_moves_the_progress(self):
        at = self._old_company().run()
        up = [u for u in at.file_uploader if str(u.key).startswith("pup_intelaka_cin_copy")][0]
        up.upload("cin.pdf", b"%PDF-1.4 test", "application/pdf").run()
        ok(self, at)
        self.assertIn("cin_copy", at.session_state["pieces"]["intelaka"])
        self.assertTrue(any("Jointe : cin.pdf" in s.value for s in at.success))
        self.assertGreater(max(p.value for p in at.get("progress")), 0)

    def test_a_file_that_is_not_what_it_says_is_refused(self):
        at = self._old_company().run()
        up = [u for u in at.file_uploader if str(u.key).startswith("pup_intelaka_cin_copy")][0]
        up.upload("cin.pdf", b"\x89PNG\r\n\x1a\n----", "application/pdf").run()
        ok(self, at)
        self.assertNotIn("cin_copy", at.session_state["pieces"]["intelaka"])
        self.assertTrue(any("ne correspond pas" in e.value for e in at.error))

    def test_pieces_reach_the_pack_the_documents_and_the_agent(self):
        import io, zipfile
        at = self._old_company()
        at.session_state["pieces"] = {"intelaka": {"cin_copy": ("cin.pdf", b"%PDF-1.4 test")}}
        at.run()
        [b for b in at.button if b.key == "build_intelaka"][0].click().run()
        ok(self, at)
        pack = at.session_state["dossier_out"]["intelaka"]
        self.assertTrue(pack["report"]["pieces"])
        with zipfile.ZipFile(io.BytesIO(pack["files"]["Plan_de_financement.docx"] if "Plan_de_financement.docx" in pack["files"] else
                                        [v for k, v in pack["files"].items() if "inancement" in k][0])) as z:
            import re
            self.assertTrue(re.search(r"P\d\d_Copie_de_la_CIN", z.read("word/document.xml").decode("utf-8")))

    def test_demo_mode_offers_specimens_never_a_cin(self):
        with mock.patch.dict(os.environ, {"FUNDPILOT_DEMO": "1"}):
            at = self._old_company().run()
            ok(self, at)
            [b for b in at.button if b.key == "spec_intelaka"][0].click().run()
            ok(self, at)
        held = at.session_state["pieces"]["intelaka"]
        self.assertTrue(held)
        self.assertNotIn("cin_copy", held)
        self.assertTrue(all(n.startswith("SPECIMEN_") for n, _ in held.values()))

    def test_without_demo_mode_there_is_no_specimen_button(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("FUNDPILOT_DEMO", None)
            at = self._old_company().run()
        self.assertFalse([b for b in at.button if b.key == "spec_intelaka"])

    def test_identity_page_shows_the_chosen_programme(self):
        at = page("4_Identite.py", timeout=120)
        at.session_state["goal_route"] = {"name": "Intelaka", "ids": ["intelaka"]}
        at.run()
        ok(self, at)
        self.assertTrue(any("Programme retenu" in c.value for c in at.caption))


if __name__ == "__main__":
    unittest.main()
