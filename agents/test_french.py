"""The assistant in French (offline, no key). Run:  python -m unittest agents.test_french -v"""
import unittest

from agents import schema
from agents.graph import Deps
from agents.llm import LLM
from agents.ranking import rank
from agents.runner import Assistant
from agents.test_agents import IDENT, KB, RETR, TODAY, texts
from kb import eligibility as elig


def fr_assistant():
    return Assistant(Deps(kb=KB, retriever=RETR, llm=LLM(), today=TODAY, lang="fr"))


class TestFrenchAssistant(unittest.TestCase):
    def test_the_interview_is_in_french_and_french_answers_are_understood(self):
        a = fr_assistant()
        first = a.start("t", IDENT)
        self.assertIn("Votre identité est vérifiée", first[0]["text"])
        self.assertIn("âge", (first[0]["text"] + texts(first, "question")).lower())
        for answer in ("sarl", "2", "tourisme", "3", "1"):
            out = a.send("t", answer)
        out += a.send("t", "assez")
        st = a.state("t")
        self.assertEqual(st["profile"]["legal_status"], "sarl")
        self.assertEqual(st["profile"]["sector"], "tourism")                    # « tourisme » is understood
        self.assertIn("Programmes qui correspondent", texts(out, "ranking"))
        self.assertNotIn("Programs that fit", texts(out, "ranking"))

    def test_french_option_names_are_accepted_by_the_parser(self):
        self.assertEqual(schema.coerce("sex", "Femme"), ("F", None))
        self.assertEqual(schema.coerce("sex", "un homme"), ("M", None))
        self.assertEqual(schema.coerce("stage", "prototype")[0], "prototype_mvp")
        self.assertEqual(schema.coerce("sector", "Industrie")[0], "industry")
        self.assertEqual(schema.coerce("priority_groups", "zone rurale, jeune femme")[0], ["rural", "young_woman"])
        self.assertEqual(schema.coerce("legal_status", "coopérative")[0], "cooperative")
        self.assertEqual(schema.coerce("has_patent", "oui"), (True, None))
        self.assertTrue(schema.is_skip("passer") and schema.is_skip("je passe"))

    def test_questions_exist_in_french_for_every_field(self):
        for k in schema.BY_KEY:
            q = schema.question(k, "fr")
            self.assertTrue(q and not q.startswith(schema.BY_KEY[k]["label"] + "?"), k)
            self.assertIn(k in schema.FR.FORM, (True,), k)

    def test_english_is_unchanged_by_default(self):
        self.assertIn("(yes / no)", schema.question("has_patent"))
        self.assertIn("(oui / non)", schema.question("has_patent", "fr"))

    def test_the_french_ranking_keeps_the_same_order(self):
        prof = {"annual_turnover_mdh": 3, "company_age_years": 2, "sector": "tourism", "amount_needed_mdh": 1, "legal_status": "sarl"}
        res = elig.evaluate_all(prof, KB)
        en = rank(res, prof, KB, TODAY)
        fr = rank(res, prof, KB, TODAY, "fr")
        self.assertEqual([x["program_id"] for x in en["ranked"]], [x["program_id"] for x in fr["ranked"]])
        self.assertEqual([x["score"] for x in en["ranked"]], [x["score"] for x in fr["ranked"]])
        self.assertTrue(any("règles obligatoires" in " ".join(x["why"]) or "à confirmer" in " ".join(x["why"]) for x in fr["ranked"]))


if __name__ == "__main__":
    unittest.main()
