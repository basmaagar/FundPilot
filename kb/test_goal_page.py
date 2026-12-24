"""The Goal page driven like a user would (Streamlit's AppTest, no browser): python -m unittest kb.test_goal_page"""
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parent.parent / "pages" / "3_Goal.py")


def sub(at):
    return [s.value for s in at.subheader]


def press(at, label):
    [b for b in at.button if b.label == label][0].click().run()


class TestGoalWizard(unittest.TestCase):
    def setUp(self):                                     # no real n8n, no real .env, no callback server in a test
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
        self.dlv = Delivery(out_dir=self.tmp.name)
        services.get_delivery = lambda: self.dlv

    def tearDown(self):
        self.services.get_delivery = self.old
        self.env.stop()
        self.tmp.cleanup()

    def start(self):
        at = AppTest.from_file(PAGE, default_timeout=60).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        return at

    def to_numbers(self, at, goal="goal_equipment", status="st_sarl"):
        at.button(key=goal).click().run()
        at.button(key=status).click().run()
        self.assertEqual(sub(at), ["Les chiffres"])

    def fill(self, at, cost=2_000_000, own=400_000, age=2.0, turn=1_500_000):
        ni = at.number_input
        ni[0].set_value(cost)
        ni[1].set_value(own)
        if len(ni) > 2:
            ni[2].set_value(age)
            ni[3].set_value(turn)
        press(at, "Continuer")

    def test_it_opens_on_the_goal_choice(self):
        self.assertEqual(sub(self.start()), ["À quoi sert l'argent ?"])

    def test_exact_figures_are_required(self):
        at = self.start()
        self.to_numbers(at)
        press(at, "Continuer")
        self.assertEqual(sub(at), ["Les chiffres"])
        self.assertTrue(at.error)

    def test_the_contribution_cannot_cover_the_whole_project(self):
        at = self.start()
        self.to_numbers(at)
        self.fill(at, cost=1_000_000, own=1_000_000)
        self.assertEqual(sub(at), ["Les chiffres"])
        self.assertIn("rien à financer", " ".join(e.value for e in at.error))

    def test_a_business_not_created_yet_is_not_asked_for_turnover(self):
        at = self.start()
        self.to_numbers(at, "goal_creation", "st_none_yet")
        self.assertEqual(len(at.number_input), 2)

    def test_the_hiring_goal_asks_for_the_number_of_jobs(self):
        at = self.start()
        self.to_numbers(at, "goal_hiring")
        self.assertEqual(len(at.number_input), 5)

    def test_the_whole_path_to_the_routes_and_back(self):
        at = self.start()
        self.to_numbers(at)
        self.fill(at)
        self.assertEqual(sub(at), ["Qu'est-ce qui compte le plus pour vous ?"])
        at.button(key="crit_cost").click().run()
        self.assertEqual(sub(at), ["Dans quel secteur l'entreprise travaille-t-elle ?"])
        self.assertEqual([m.label for m in at.metric], ["Programmes encore possibles", "Écartés"])
        press(at, "Voir mes pistes maintenant")
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(at.radio(key="res_crit").value, "cost")
        self.assertEqual([t.label for t in at.tabs], ["Pourquoi", "Documents", "E-mail à moi-même", "Étape suivante"])
        self.assertTrue(len(at.dataframe) == 1)
        press(at, "Retour")
        self.assertEqual(sub(at), ["Dans quel secteur l'entreprise travaille-t-elle ?"])

    def test_a_sector_that_a_programme_excludes_changes_the_count(self):
        at = self.start()
        self.to_numbers(at)
        self.fill(at)
        at.button(key="crit_amount").click().run()
        before = [m.value for m in at.metric]
        press(at, "Immobilier")
        after = [m.value for m in at.metric] if at.metric else None
        self.assertNotEqual(before, after)

    def test_restart_goes_back_to_the_beginning(self):
        at = self.start()
        self.to_numbers(at)
        self.fill(at)
        at.button(key="crit_amount").click().run()
        press(at, "Voir mes pistes maintenant")
        press(at, "Recommencer")
        self.assertEqual(sub(at), ["À quoi sert l'argent ?"])

    def test_english_can_be_chosen(self):
        at = self.start()
        at.segmented_control(key="lang_pick").set_value("EN").run()
        self.assertEqual(sub(at), ["What is the money for?"])
        self.to_numbers_en(at)

    def to_numbers_en(self, at):
        at.button(key="goal_equipment").click().run()
        at.button(key="st_sarl").click().run()
        self.assertEqual(sub(at), ["The figures"])

    def to_result(self, at):
        self.to_numbers(at)
        self.fill(at)
        at.button(key="crit_amount").click().run()
        press(at, "Voir mes pistes maintenant")
        self.assertFalse(at.exception, [e.value for e in at.exception])

    def test_without_n8n_the_page_says_so_and_offers_the_download(self):
        at = self.start()
        self.to_result(at)
        self.assertTrue(any("n8n" in c.value for c in at.caption))
        self.assertFalse(any(t.label == "Votre adresse e-mail" for t in at.text_input))

    def test_with_n8n_the_note_goes_only_after_the_box_is_ticked(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from delivery import Delivery
        from delivery.test_receipt import SECRET, FakeN8n
        n8n = FakeN8n()
        try:
            self.dlv = Delivery(webhook_url=n8n.base + "fundpilot-submit", secret=SECRET, out_dir=self.tmp.name + "/n")
            at = self.start()
            self.to_result(at)
            at.text_input(key="mail_to").set_value("me@example.com").run()
            self.assertTrue(at.button(key="mail_send").disabled)           # not ticked yet
            at.checkbox(key="mail_ok").check().run()
            at.button(key="mail_send").click().run()
            self.assertEqual(len(n8n.calls), 1)
            body = n8n.calls[0]["body"]
            self.assertEqual(body["recipient"], "me@example.com")
            self.assertIn("Documents à réunir", body["body"])
            self.assertTrue(any("En file" in i.value for i in at.info))
        finally:
            n8n.close()


if __name__ == "__main__":
    unittest.main()
