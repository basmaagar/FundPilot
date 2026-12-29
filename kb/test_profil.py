"""Forme juridique, chiffre d'affaires par tranche, secteur « industrie » : ce que le profil dit aux règles (python -m unittest kb.test_profil)."""
import unittest

from kb import documents as D
from kb import eligibility as elig

KB = elig.load_kb()
P = {p["id"]: p for p in KB["programs"]}
FULL = {"annual_turnover_mdh": 40, "company_age_years": 6, "amount_needed_mdh": 5, "debt_ratio": 3}       # CapAccess : tout est rempli
PERSONS = ("auto_entrepreneur", "personne_physique", "cooperative", "association", "other")


def rule(op, value, field="annual_turnover_mdh"):
    return {"field": field, "op": op, "value": value}


class TestForme(unittest.TestCase):
    def test_a_person_is_never_eligible_to_a_programme_reserved_for_companies(self):
        for legal in PERSONS:
            self.assertEqual(elig.evaluate(P["capaccess"], {**FULL, "legal_status": legal})["verdict"], "unknown", legal)
        for legal in ("sarl", "sa"):
            self.assertEqual(elig.evaluate(P["capaccess"], {**FULL, "legal_status": legal})["verdict"], "eligible", legal)

    def test_a_programme_open_to_individuals_still_accepts_them(self):
        p = {"annual_turnover_mdh": 0.2, "company_age_years": 1, "sector": "crafts", "legal_status": "personne_physique"}
        self.assertEqual(elig.evaluate(P["intelaka"], p)["verdict"], "eligible")

    def test_a_missing_answer_never_makes_a_programme_ineligible(self):
        for prog in KB["programs"]:
            self.assertEqual(elig.evaluate(prog, {})["unmet"], [], prog["id"])

    def test_an_unanswered_legal_form_is_listed_as_to_confirm(self):
        note = next(n for n in elig.evaluate(P["capaccess"], FULL)["soft_notes"] if n["id"] == "company_form")
        self.assertEqual((note["result"], note["needs"]), ("to_confirm", ["legal_status"]))

    def test_the_known_programme_path_asks_for_the_legal_form(self):
        from services import programme
        self.assertIn("legal_status", programme.needed_fields({}, "capaccess"))


class TestIndustrie(unittest.TestCase):
    def test_every_sector_has_one_documented_meaning(self):
        from agents import schema
        yes, ask = set(elig.INDUSTRY_YES), set(elig.INDUSTRY_TO_CONFIRM)
        self.assertFalse(yes & ask)
        self.assertLessEqual(yes | ask, set(schema.SECTORS))
        for s in schema.SECTORS:
            self.assertIs(elig.derive({"sector": s}).get("is_industry"), True if s in yes else None if s in ask else False, s)
        self.assertNotIn("is_industry", elig.derive({}))


class TestTranches(unittest.TestCase):
    def test_a_bracket_settles_a_rule_only_when_it_is_entirely_on_one_side(self):
        for band, op, value, want in (("1_10", "<=", 10, True), ("10_200", "<=", 10, False), ("10_200", "between", [10, 200], True), ("1_10", "between", [10, 200], False),
                                      ("10_200", "between", [10, 500], True), ("10_200", "<=", 50, None), ("gt_500", "<", 200, False), ("gt_500", ">=", 1, True),
                                      ("lt_1", ">=", 1, False), ("200_500", "between", [100, 300], None)):
            self.assertIs(elig.check(rule(op, value), {"turnover_band": band}), want, (band, op, value))

    def test_the_exact_figure_wins_over_the_bracket(self):
        self.assertIs(elig.check(rule("<=", 10), {"turnover_band": "gt_500", "annual_turnover_mdh": 3}), True)

    def test_a_bracket_that_does_not_settle_the_rule_asks_for_the_exact_figure(self):
        p = {"turnover_band": "10_200"}
        self.assertEqual(elig.missing_fields(rule("<=", 50), p), ["annual_turnover_mdh"])

    def test_every_bracket_has_its_two_labels(self):
        from agents import fr_labels
        from services import goal
        self.assertEqual(set(elig.TURNOVER_BANDS), set(fr_labels.OPT["turnover_band"]))
        self.assertEqual(set(elig.TURNOVER_BANDS), set(goal.texts("fr").BAND))


class TestPieces(unittest.TestCase):
    def ids(self, legal, pid="capaccess"):
        return {d["id"] for d in D.resolve(P[pid], {"legal_status": legal, "company_age_years": 3})}

    def test_company_papers_are_asked_of_companies_only(self):
        self.assertLessEqual({"statuts", "rc_extract"}, self.ids("sarl"))
        for legal in ("personne_physique", "auto_entrepreneur"):
            self.assertNotIn("statuts", self.ids(legal))
        self.assertNotIn("auto_entrepreneur_card", self.ids("personne_physique", "tech_boost"))


class TestAssistant(unittest.TestCase):
    def start(self, **numbers):
        from services import goal
        ss = {}
        goal.act(ss, "choose", {"value": "equipment"})
        goal.act(ss, "status", {"value": "sarl"})
        goal.act(ss, "numbers", {"cost": 2_000_000, "own": 400_000, "age_co": 2, **numbers})
        return goal, ss

    def test_the_turnover_is_optional_and_can_be_a_bracket(self):
        goal, ss = self.start()
        self.assertNotIn("annual_turnover_mdh", goal.base_profile(ss["w"]))
        goal, ss = self.start(band="1_10")
        self.assertEqual(goal.base_profile(ss["w"])["turnover_band"], "1_10")
        goal, ss = self.start(band="1_10", turn=1_500_000)
        self.assertNotIn("turnover_band", goal.base_profile(ss["w"]))

    def test_an_unknown_bracket_is_refused(self):
        from services import ServiceError
        with self.assertRaises(ServiceError):
            self.start(band="beaucoup")


if __name__ == "__main__":
    unittest.main()
