"""The two ways in (home -> programme or goal) and the gate before the dossier: home page, programme page (questions, verdict, hand-off),
identity page entry, and the dossier button that stays locked until the identity is verified.
Run: python -m unittest ui.test_flow"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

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

    def test_identity_page_shows_the_chosen_programme(self):
        at = page("4_Identite.py", timeout=120)
        at.session_state["goal_route"] = {"name": "Intelaka", "ids": ["intelaka"]}
        at.run()
        ok(self, at)
        self.assertTrue(any("Programme retenu" in c.value for c in at.caption))


if __name__ == "__main__":
    unittest.main()
