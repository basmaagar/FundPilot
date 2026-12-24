"""The guided journey keeps what the person already gave: what the Goal page collected, the age and sex on the verified ID card, and
the programmes of the chosen route (even if the Assistant page was opened first, or the browser was refreshed).
Run: python -m unittest ui.test_journey"""
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "2_Assistant.py")
IDENT = {"first_name": "SALMA", "last_name": "ALAMI", "birth_date": "1990-03-12", "sex": "F", "cin": "AB123456"}
GOAL = {"legal_status": "sarl", "purpose": "working_capital", "project_cost_mdh": 2.0, "amount_needed_mdh": 1.6}
ROUTE = {"name": "Tech Start", "ids": ["tech_start"]}


def verified(at):
    at.session_state["confirmed"] = IDENT
    at.session_state["face"] = {"match": True}
    at.session_state["liveness"] = True
    return at


def known(at):
    return [c.value for c in at.caption if "Déjà repris" in c.value]


class TestJourney(unittest.TestCase):
    def setUp(self):             # never the real delivery (.env, n8n, callback server): the page gets a disabled one, like in test_goal_page
        import os
        from unittest import mock
        self.env = mock.patch.dict(os.environ)             # nothing a test loads from .env (n8n URLs, keys) may leak out or in
        self.env.start()
        for k in [k for k in os.environ if k.startswith("FUNDPILOT_N8N") or k.startswith("FUNDPILOT_DELIVERY")]:
            del os.environ[k]
        from delivery import Delivery
        from ui import services
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.services, self.old = services, services.get_delivery
        dlv = Delivery(out_dir=self.tmp.name)
        services.get_delivery = lambda: dlv

    def tearDown(self):
        self.services.get_delivery = self.old
        self.env.stop()
        self.tmp.cleanup()

    def open(self):
        return AppTest.from_file(PAGE, default_timeout=90)

    def test_goal_answers_age_and_route_arrive_without_retyping(self):
        at = verified(self.open())
        at.session_state["goal_profile"], at.session_state["goal_route"] = dict(GOAL), dict(ROUTE)
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(at.multiselect[0].value, ["tech_start"])
        text = " ".join(known(at))
        for expected in ("Âge", "Sexe : Femme", "Statut juridique : SARL", "Montant à financer"):
            self.assertIn(expected, text)

    def test_page_opened_before_the_goal_still_gets_the_route(self):
        at = self.open().run()
        self.assertEqual(at.multiselect[0].value, [])
        verified(at)
        at.session_state["goal_profile"], at.session_state["goal_route"] = dict(GOAL), dict(ROUTE)
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(at.multiselect[0].value, ["tech_start"])
        self.assertIn("Âge", " ".join(known(at)))               # the age is added even though the thread started before the ID check

    def test_the_id_card_never_overwrites_a_value_already_known(self):
        at = verified(self.open())
        at.session_state["goal_profile"] = {**GOAL, "age": 52}
        at.session_state["goal_route"] = dict(ROUTE)
        at.run()
        self.assertIn("Âge : 52", " ".join(known(at)))

    def test_a_programme_removed_by_the_person_is_not_put_back(self):
        at = verified(self.open())
        at.session_state["goal_profile"], at.session_state["goal_route"] = dict(GOAL), dict(ROUTE)
        at.run()
        at.multiselect[0].set_value([]).run()
        self.assertEqual(at.multiselect[0].value, [])

    def test_the_journey_choices_survive_a_refresh(self):
        from ui import persist
        for key in ("goal_route", "goal_profile", "sel_programs", "stage_asst"):
            self.assertIn(key, persist.KEYS)


if __name__ == "__main__":
    unittest.main()
