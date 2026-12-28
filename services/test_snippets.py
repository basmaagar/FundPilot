"""Textes réutilisables : enregistrés sur demande, repris dans un autre dossier, sans appel au modèle.
Lancer :  python -m unittest services.test_snippets"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services import test_services as T                     # d'abord : il neutralise les clés et n8n
from agents.llm import LLM
from dossier import formal
from services import ServiceError, dossier, local, snippets

TEXT = "Atelier de savons artisanaux vendus aux hôtels et aux boutiques de la région."
PROFILE = "Responsable de production, six ans d'expérience en agroalimentaire."


class Spy(LLM):
    """Un modèle qui note ce qu'on lui envoie et ne répond rien : les textes de repli servent."""
    available = True

    def __init__(self):
        self.prompts = []

    def extract(self, prompt, system=""):
        self.prompts.append(prompt)

    write = extract


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "textes.json"
        p = mock.patch.dict(os.environ, {"FUNDPILOT_SNIPPETS": str(self.file)})
        p.start()
        self.addCleanup(p.stop)

    def desk(self, **record):
        ss = {**T.ready_session(**record), "sel_programs": ["intelaka"]}
        return dossier.Desk(ss, {"profile": ss["goal_profile"]}, "intelaka")

    def fields(self, d):
        return {f["key"]: f for g in dossier.desk_view(d, False)["groups"] for f in g["fields"]}


class TestStore(Base):
    def test_nothing_is_saved_without_the_click(self):
        d = self.desk()
        dossier.desk_view(d, False)
        dossier.build_job(d)(None, None)
        self.assertFalse(self.file.exists())

    def test_an_id_number_is_refused_even_with_a_confirmation(self):
        known = local.known_identity(T.ready_session())
        for bad in ("Atelier, CIN AB123456", "Atelier, CIN ab123456", "Atelier, CIN AB 123 456", "Atelier, numéro K98765", "Compte 011780000012345678901234"):
            with self.assertRaises(ServiceError, msg=bad):
                snippets.save("project_description", bad, known, confirm=True)
        for bad in ("court", "x" * 1501):
            with self.assertRaises(ServiceError):
                snippets.save("project_description", bad)
        with self.assertRaises(ServiceError):
            snippets.save("autre", TEXT)
        self.assertFalse(self.file.exists())

    def test_a_name_a_phone_or_an_email_asks_first(self):
        known = local.known_identity(T.ready_session())
        for text, what in ((TEXT + " Par Youssef Bennani.", "un nom de personne"), (TEXT + " Tél. 06 12 34 56 78", "un numéro de téléphone"), (TEXT + " a@example.com", "une adresse e-mail")):
            self.assertEqual(snippets.save("project_description", text, known), [what])
            self.assertFalse(self.file.exists())
        self.assertEqual(snippets.save("project_description", text, known, confirm=True), [])
        self.assertTrue(self.file.exists())

    def test_export_delete_one_delete_all(self):
        for k in snippets.KINDS:
            snippets.save(k, TEXT)
        self.assertEqual([s["kind"] for s in snippets.export()["snippets"]], list(snippets.KINDS))
        snippets.delete("cv_profile")
        self.assertEqual(set(snippets.texts()), {"project_description", "activity_summary"})
        snippets.delete_all()
        self.assertFalse(self.file.exists())


class TestReuse(Base):
    def test_an_empty_field_is_filled_marked_and_still_editable(self):
        snippets.save("project_description", TEXT)
        d = self.desk(project_summary="")
        f = self.fields(d)["project_summary"]
        self.assertEqual((f["suggestion"], f["reused"]), (TEXT, True))
        self.assertEqual(d.dos.record["project_summary"], "")   # proposé, pas encore enregistré
        dossier.fill(d, {"project_summary": TEXT})
        self.assertEqual(dossier.desk_view(d, False)["reused"], ["Description du projet"])
        d = self.desk(project_summary="")
        dossier.fill(d, {"project_summary": TEXT + " Et en ligne."})
        self.assertEqual(dossier.desk_view(d, False)["reused"], [])

    def test_an_answer_already_given_is_never_replaced(self):
        snippets.save("project_description", TEXT)
        d = self.desk()
        self.assertEqual(self.fields(d), {})
        self.assertNotEqual(d.dos.record["project_summary"], TEXT)

    def test_the_model_is_not_called_for_a_reused_field(self):
        snippets.save("project_description", TEXT)
        d = self.desk(project_summary="")
        dossier.fill(d, {"project_summary": TEXT})
        with mock.patch.object(formal, "model_rewrite", return_value={}) as rewrite:
            dossier.build_job(d)(Spy(), None)
        sent = rewrite.call_args[0][0]
        self.assertNotIn("project_summary", sent)
        self.assertIn("offer", sent)
        with mock.patch.object(formal, "model_rewrite", return_value={}) as rewrite:
            dossier.build_job(self.desk())(Spy(), None)
        self.assertIn("project_summary", rewrite.call_args[0][0])

    def test_the_cv_profile(self):
        snippets.save("cv_profile", PROFILE)
        d, llm = self.desk(), Spy()
        cv = dossier.desk_view(d, False)["cv"]
        if cv is None:
            self.skipTest("ce programme ne demande pas de CV")
        self.assertEqual((cv["profile"], cv["reused"]), (PROFILE.rstrip(), True))
        dossier.propose_cv(d, llm)
        self.assertEqual(llm.prompts, [])
        with mock.patch.object(dossier.dag, "build_all") as build:
            dossier.build_job(d)(None, None)
        self.assertEqual(build.call_args[0][0].record["cv"]["profile"], PROFILE)
        self.assertNotIn("cv", d.dos.record)
        dossier.set_cv(d, {**cv, "profile": "Un autre profil, écrit pour ce programme."})
        self.assertFalse(dossier.desk_view(d, False)["cv"]["reused"])


if __name__ == "__main__":
    unittest.main()
