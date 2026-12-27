"""Smoke tests of the Assistant page with Streamlit's AppTest. Run:  python -m unittest ui.test_ui -v"""
import os
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:                                   # old Streamlit
    AppTest = None

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pages", "2_Assistant.py")


@unittest.skipIf(AppTest is None, "streamlit.testing is not available")
class TestAssistantPage(unittest.TestCase):
    def setUp(self):
        os.environ["GEMINI_API_KEY"] = ""

    def test_page_loads_with_its_sections(self):
        at = AppTest.from_file(PAGE, default_timeout=120).run()
        self.assertFalse(at.exception)
        self.assertIn("# Préparer votre dossier", [m.value for m in at.markdown])
        labels = [e.label for e in at.expander]
        self.assertEqual([x for x in ("Compléter mon profil", "Poser une question", "Comparer tous les programmes") if x not in labels], [])

    def test_profile_survives_a_browser_refresh(self):
        at = AppTest.from_file(PAGE, default_timeout=120).run()
        sid = at.query_params.get("sid")
        self.assertTrue(sid)
        at.number_input(key="pf0_age").set_value(31)
        at.selectbox(key="pf0_legal_status").select("sarl")
        [b for b in at.button if b.label == "Enregistrer mon profil"][0].click()
        at.run()
        known = lambda page: next(c.value for c in page.caption if "Déjà repris" in c.value)
        self.assertIn("Âge : 31", known(at))
        refreshed = AppTest.from_file(PAGE, default_timeout=120)      # a brand-new browser session ...
        refreshed.query_params["sid"] = sid                           # ... with the same address
        refreshed.run()
        self.assertFalse(refreshed.exception)
        self.assertIn("Âge : 31", known(refreshed))

    def test_a_forged_session_id_is_replaced(self):
        at = AppTest.from_file(PAGE, default_timeout=120)
        at.query_params["sid"] = "../../etc/passwd"
        at.run()
        self.assertNotEqual(at.query_params.get("sid"), "../../etc/passwd")


if __name__ == "__main__":
    unittest.main()