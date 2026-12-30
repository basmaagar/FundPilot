"""Les montants se saisissent en MAD et les règles comptent en MDH : la conversion se fait au serveur, une seule fois, et jamais par erreur d'un facteur un million.
Lancer :  python -m unittest services.test_unites"""
import unittest
from datetime import date

from agents import schema
from kb import eligibility as elig
from kb import financement as fin
from kb import goal as G
from services import ServiceError, dossier, goal, programme, texts

JUSTE = {9_999_999: ("eligible", "ineligible"), 10_000_000: ("eligible", "eligible"), 10_000_001: ("ineligible", "eligible"),
         200_000_000: ("ineligible", "eligible"), 200_000_001: ("ineligible", "ineligible")}      # chiffre d'affaires en MAD -> (Istitmar TPE, Istitmar PME)


class TestConversion(unittest.TestCase):
    def test_the_istitmar_limits_from_the_programme_screen(self):
        for mad, wanted in JUSTE.items():
            for pid, legal, own, verdict in (("istitmar_tpe", "sarl", 10, wanted[0]), ("istitmar_pme", "sa", 20, wanted[1])):
                ss = {"prog_pick": pid}
                programme.answer(ss, {"legal_status": legal, "sector": "industry", "own_contribution_pct": own, "annual_turnover_mad": mad})
                v = programme.view(ss)
                self.assertEqual(v["verdict"], verdict, (pid, mad))
                field = next(f for g in v["groups"] for f in g["fields"] if f["key"] == "annual_turnover_mad")
                self.assertEqual((field["value"], field["unit"], field["kind"]), (mad, "mad", "int"))      # relu tel que saisi
                self.assertIn("(MAD)", field["label"])

    def test_the_goal_screen_and_the_programme_screen_agree(self):
        for mad in JUSTE:
            w = {**goal.fresh(), "legal": "sarl", "age_co": 5, "turn": mad}
            self.assertEqual(goal.base_profile(w)["annual_turnover_mdh"], texts.clean_values({"annual_turnover_mad": mad})["annual_turnover_mdh"])

    def test_every_amount_makes_the_round_trip(self):
        for mad in (0, 1, 250_000, 333_333, 1_234_567, 9_999_999, 999_999_999_999):
            for k in ("annual_turnover_mad", "project_cost_mad", "amount_needed_mad"):
                inside = texts.clean_values({k: mad})
                shown = {f["key"]: f["value"] for g in texts.form_groups(inside) for f in g["fields"]}
                self.assertEqual(shown[k], mad)

    def test_an_amount_in_mdh_is_never_taken_for_mad(self):
        self.assertEqual(texts.clean_values({"annual_turnover_mdh": 10}), {})                 # l'ancien nom : ignoré
        for bad in (0.25, 1.5, -1, True, "10", float("nan"), float("inf"), 1e15):
            with self.assertRaisesRegex(ServiceError, "en dirhams"):
                texts.clean_values({"annual_turnover_mad": bad})
        labels = [f["label"] for g in texts.form_groups({}) for f in g["fields"] if f["unit"] == "mad"]
        self.assertEqual(len(labels), 3)
        self.assertTrue(all("(MAD)" in x and "MDH" not in x for x in labels))

    def test_an_amount_typed_in_the_chat(self):
        for text, mdh in (("1,5 MDH", 1.5), ("2 millions", 2), ("500 000 DH", .5), ("1500000", 1.5), ("10 000 000", 10), ("250 mille", .25), ("800 dirhams", .0008), ("0", 0)):
            self.assertEqual(schema.parse_answer("annual_turnover_mdh", text, "fr"), ({"annual_turnover_mdh": mdh}, False), text)
        for text in ("3", "1,5", "environ"):                                                # 3 MAD ou 3 MDH ? redemandé
            self.assertEqual(schema.parse_answer("annual_turnover_mdh", text, "fr"), ({}, False), text)
        self.assertIn("en MAD", schema.question("annual_turnover_mdh", "fr"))


class TestShown(unittest.TestCase):
    def test_what_was_kept_is_read_in_plain_french(self):
        lines = dossier.known_lines({"annual_turnover_mdh": 0.0, "amount_needed_mdh": .25, "company_age_years": 0.0, "debt_ratio": 2.5})
        self.assertEqual([x.split(" : ")[1] for x in lines], ["0 MAD", "250 000 MAD", "0", "2,5"])

    def test_an_excluded_credit_shows_the_length_the_base_knows(self):
        _, out = G.candidates({"goal": "expansion", "cost_mdh": 9, "need_mdh": 6}, {"legal_status": "sarl", "company_age_years": 1, "annual_turnover_mdh": .5}, today=date(2026, 12, 30))
        cap = next(e for e in out if e["program_id"] == "capaccess")
        self.assertEqual(fin.duration_text(cap["duration"]), "jusqu'à 144 mois (12 ans)")

    def test_dates_and_titles_are_in_french(self):
        self.assertEqual([fin.jour(d) for d in ("2026-11-25", "2026-08", "2026", None)], ["25/11/2026", "08/2026", "2026", None])
        self.assertEqual(fin.jour("2026-11-25", "en"), "2026-11-25")
        for pid in texts.PROGS:
            card = texts.program_card(next(r for r in elig.evaluate_all({}) if r["program_id"] == pid), {})
            self.assertRegex(card["last_checked"], r"^\d\d/\d\d/\d{4}$")
            for s in card["sources"]:
                self.assertNotRegex(s["date"], r"\d{4}-\d\d")
                self.assertNotRegex(s["title"], r"(?i)\b(the|sheet|brochure\b$|procedures|launch|decree|improving|solutions$|aout|detail|general page|desormais|beneficier|a projets)\b")
            self.assertNotIn("appui a ", card["name"])


if __name__ == "__main__":
    unittest.main()
