import copy
import re
import unittest

from dossier import test_env  # noqa: F401 - never the real audit log of data/
import zipfile
from io import BytesIO

from dossier import agent as A, cv, sample as S, templates as T
from kb import eligibility as elig

PROG = next(p for p in elig.load_kb()["programs"] if p["id"] == "intelaka")
CV = {"profile": "", "experiences": cv.parse_experiences("2018-2024 | Responsable de production | Coopérative X, Salé | Pilotage d'une équipe ; Contrôle qualité\n2016-2018 | Assistant | Cabinet Atlas"),
      "education": cv.parse_education("2016 | Licence en gestion | Université Mohammed V"),
      "skills": ["Gestion d'équipe", "Contrôle qualité", "Budget"], "languages": cv.parse_languages("Arabe : langue maternelle, Français : courant"),
      "tools": ["Excel"], "achievements": ["Certification HACCP"]}


def ctx_for(**extra):
    rec = copy.deepcopy(S.SAMPLE_RECORD)
    rec.update(extra)
    return T.make_context(rec, PROG, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE)


class Parsing(unittest.TestCase):
    def test_experiences_lines(self):
        e = cv.parse_experiences("2018-2024 | Chef | Org | a ; b\nSeul poste")
        self.assertEqual(e[0], {"period": "2018-2024", "title": "Chef", "org": "Org", "missions": ["a", "b"]})
        self.assertEqual(e[1]["title"], "Seul poste")

    def test_languages_and_lists(self):
        self.assertEqual(cv.parse_languages("arabe : langue maternelle, Français - courant, anglais"),
                         [{"name": "Arabe", "level": "langue maternelle"}, {"name": "Français", "level": "courant"}, {"name": "Anglais", "level": ""}])
        self.assertEqual(cv.parse_list("a, b;\nc"), ["a", "b", "c"])

    def test_round_trip_through_the_form_text(self):
        n = cv.normalize(CV)
        self.assertEqual(cv.parse_experiences(cv.format_experiences(n["experiences"])), n["experiences"])
        self.assertEqual(cv.parse_education(cv.format_education(n["education"])), n["education"])
        self.assertEqual(cv.parse_languages(cv.format_languages(n["languages"])), n["languages"])

    def test_old_free_text_is_split(self):
        o = cv.from_text(S.SAMPLE_RECORD["education_experience"])
        self.assertTrue(any("Licence" in e["degree"] and e["year"] == "2016" for e in o["education"]))
        self.assertTrue(o["experiences"])

    def test_text_summary_feeds_the_other_documents(self):
        t = cv.to_text(CV)
        self.assertIn("Licence en gestion", t)
        self.assertIn("Responsable de production", t)


class Hints(unittest.TestCase):
    def test_complete_cv_has_no_hint_and_a_thin_one_has_some(self):
        self.assertEqual(cv.hints(CV), [])
        self.assertTrue(cv.hints({"experiences": [{"title": "x"}]}))


class Profile(unittest.TestCase):
    class Fake:
        available = True

        def __init__(self, text):
            self.text = text

        def extract(self, p, system=""):
            return {"profile": self.text}

    def test_without_model_it_is_composed_from_facts(self):
        t, o = cv.propose_profile(S.SAMPLE_RECORD, CV, None)
        self.assertEqual(o, "template")
        self.assertIn("Responsable de production", t)

    def test_model_text_with_an_invented_number_is_refused(self):
        bad = "Responsable de production reconnu, il compte vingt ans de métier et a dirigé 250 personnes dans plusieurs sociétés, avec une approche rigoureuse de la qualité et du budget."
        t, o = cv.propose_profile(S.SAMPLE_RECORD, CV, self.Fake(bad))
        self.assertEqual(o, "template")
        self.assertNotIn("250", t)

    def test_a_clean_model_text_is_kept(self):
        ok = "Responsable de production en coopérative agroalimentaire, il maîtrise la gestion d'équipe, le contrôle qualité et le suivi budgétaire. Titulaire d'une licence en gestion, il porte aujourd'hui un projet d'atelier artisanal."
        t, o = cv.propose_profile(S.SAMPLE_RECORD, CV, self.Fake(ok))
        self.assertEqual((o, t), ("model", ok))


class Output(unittest.TestCase):
    def test_html_has_the_sections_and_no_photo_nor_cin(self):
        h = cv.render_html(ctx_for(cv=CV))
        for w in ("Expérience professionnelle", "Formation", "Compétences", "Langues", "Outils", "Réalisations", "Pilotage d&#x27;une équipe"):
            self.assertIn(w, h)
        self.assertNotIn("<img", h)
        self.assertNotIn(S.SAMPLE_IDENTITY["data"]["cin_number"], h)

    def test_html_escapes_what_the_person_typed(self):
        c = dict(CV, skills=["<script>alert(1)</script>"])
        h = cv.render_html(ctx_for(cv=c))
        self.assertNotIn("<script>alert", h)

    def test_word_cv_has_no_cin_and_keeps_missions(self):
        x = zipfile.ZipFile(BytesIO(cv.to_docx(ctx_for(cv=CV)).to_bytes())).read("word/document.xml").decode("utf-8")
        self.assertIn("Contrôle qualité", x)
        self.assertNotIn(S.SAMPLE_IDENTITY["data"]["cin_number"], x)
        self.assertNotIn("À compléter", x)

    def test_legacy_record_still_makes_a_cv(self):
        x = zipfile.ZipFile(BytesIO(cv.to_docx(ctx_for()).to_bytes())).read("word/document.xml").decode("utf-8")
        self.assertIn("Licence en gestion", x)

    def test_pdf_is_added_to_the_dossier_when_a_browser_exists(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"FUNDPILOT_CV_PDF": "1"}):
            out = self._build()
        self.assertIn("CV_porteur_de_projet.docx", out["files"])
        pdf = out["files"].get("CV_porteur_de_projet.pdf")
        if pdf is None:
            self.skipTest("Chromium indisponible")
        self.assertTrue(pdf.startswith(b"%PDF"))

    def _build(self):
        return A.build_all(A.Dossier(["cv_promoters"], dict(S.SAMPLE_RECORD, cv=CV)), PROG, S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, None)

    def test_pdf_never_raises_without_a_browser(self):
        import os
        old = os.environ.get("FUNDPILOT_CHROME")
        os.environ["FUNDPILOT_CHROME"] = "/nonexistent/chrome"
        try:
            self.assertIsNone(cv.to_pdf("<p>x</p>"))
        finally:
            if old is None:
                os.environ.pop("FUNDPILOT_CHROME")
            else:
                os.environ["FUNDPILOT_CHROME"] = old


if __name__ == "__main__":
    unittest.main()
