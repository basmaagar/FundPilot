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

    def test_page_loads_with_four_tabs(self):
        at = AppTest.from_file(PAGE, default_timeout=120).run()
        self.assertFalse(at.exception)
        self.assertEqual([t.label for t in at.tabs], ["Assistant", "Programs", "My profile", "Dossier (Word)"])

    def test_profile_survives_a_browser_refresh(self):
        at = AppTest.from_file(PAGE, default_timeout=120).run()
        sid = at.query_params.get("sid")
        self.assertTrue(sid)
        at.number_input(key="pf0_age").set_value(31)
        at.selectbox(key="pf0_legal_status").select("sarl")
        [b for b in at.button if b.label == "Save my profile"][0].click()
        at.run()
        self.assertIn('"Age": 31', at.json[0].value)
        refreshed = AppTest.from_file(PAGE, default_timeout=120)      # a brand-new browser session ...
        refreshed.query_params["sid"] = sid                           # ... with the same address
        refreshed.run()
        self.assertFalse(refreshed.exception)
        self.assertIn('"Age": 31', refreshed.json[0].value)

    def test_a_forged_session_id_is_replaced(self):
        at = AppTest.from_file(PAGE, default_timeout=120)
        at.query_params["sid"] = "../../etc/passwd"
        at.run()
        self.assertNotEqual(at.query_params.get("sid"), "../../etc/passwd")


if __name__ == "__main__":
    unittest.main()