"""Tests for the goal-based ranking (python -m unittest kb.test_goal). No network, no model."""
import unittest
from datetime import date

from kb import eligibility as elig
from kb import goal as G

TODAY = date(2026, 12, 21)
SME = {"age": 40, "sex": "M", "legal_status": "sarl", "company_age_years": 6, "annual_turnover_mdh": 30, "sector": "industry",
       "province": "Tétouan", "employees": 40, "cnss_registered": True, "debt_ratio": 2, "has_public_shareholder": False,
       "large_company_capital_pct": 0}
SMALL = {"age": 27, "sex": "F", "legal_status": "sarl", "company_age_years": 2, "annual_turnover_mdh": 1.5, "sector": "industry",
         "province": "Tétouan", "employees": 5, "cnss_registered": True}


def names(routes):
    return [r["name"] for r in routes]


class TestTables(unittest.TestCase):
    def test_every_programme_in_the_tables_exists_in_the_kb(self):
        ids = {p["id"] for p in elig.load_kb()["programs"]}
        self.assertFalse(set(G.FITS) - ids, "FITS names a programme that is not in programs.json")
        self.assertFalse(set(G.MONEY) - ids)
        self.assertEqual(set(G.FITS), set(G.MONEY), "every programme needs both a fit and a money line")

    def test_every_programme_of_the_kb_has_a_goal(self):
        ids = {p["id"] for p in elig.load_kb()["programs"]}
        self.assertFalse(ids - set(G.FITS), "a new programme in the KB has no goal yet: add it to FITS and MONEY")

    def test_every_goal_has_at_least_one_programme(self):
        for g in G.GOALS:
            self.assertTrue(any(g in v for v in G.FITS.values()), g)

    def test_combinations_name_real_programmes(self):
        for c in G.COMBINATIONS:
            self.assertIn(c["a"], G.FITS)
            self.assertIn(c["b"], G.FITS)
            self.assertTrue(c["source"] and c["fr"] and c["en"], "a combination needs its source")


class TestRanking(unittest.TestCase):
    goal = {"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}

    def rank(self, crit, goal=None, prof=SMALL, today=TODAY):
        return G.rank_routes(goal or self.goal, prof, crit, today=today)

    def test_unknown_criterion_is_refused(self):
        with self.assertRaises(ValueError):
            self.rank("cheapest")

    def test_the_result_does_not_change_between_runs(self):
        a, b = self.rank("amount"), self.rank("amount")
        self.assertEqual(names(a["eligible"]), names(b["eligible"]))
        self.assertEqual(names(a["to_confirm"]), names(b["to_confirm"]))

    def test_amount_puts_the_largest_first(self):
        for grp in ("eligible", "to_confirm"):
            vals = [r["amount"] or 0 for r in self.rank("amount", prof=SME, goal={"goal": "expansion", "cost_mdh": 9, "need_mdh": 6})[grp]]
            self.assertEqual(vals, sorted(vals, reverse=True))

    def test_cost_puts_grants_before_credit(self):
        tiers = [r["cost_tier"] for r in self.rank("cost", goal={"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6})["to_confirm"]]
        self.assertEqual(tiers, sorted(tiers))

    def test_paperwork_puts_the_fewest_documents_first(self):
        for grp in ("eligible", "to_confirm"):
            docs = [r["docs"] for r in self.rank("paperwork")[grp]]
            self.assertEqual(docs, sorted(docs))

    def test_speed_puts_published_times_first_and_unknown_last(self):
        days = [r["days"] for r in self.rank("speed")["eligible"]]
        known = [d for d in days if d is not None]
        self.assertEqual(days[:len(known)], sorted(known))
        self.assertTrue(all(d is None for d in days[len(known):]))
        self.assertIn(2, days)                                     # Damane Express publishes 48 hours

    def test_no_time_is_invented(self):
        for r in self.rank("speed")["eligible"] + self.rank("speed")["to_confirm"]:
            if r["days"] is None:
                self.assertTrue("non publié" in r["time"] or "Aucun délai" in r["time"], r["time"])

    def test_a_route_that_needs_information_is_never_in_the_eligible_group(self):
        r = self.rank("amount")
        self.assertTrue(all(x["verdict"] == "eligible" for x in r["eligible"]))
        self.assertTrue(all(x["verdict"] != "eligible" for x in r["to_confirm"]))

    def test_an_ineligible_programme_is_left_out_with_its_rule(self):
        r = self.rank("amount", prof=SME, goal={"goal": "expansion", "cost_mdh": 9, "need_mdh": 6})
        gone = {e["program_id"]: e["reason"] for e in r["excluded"]}
        self.assertIn("intelaka", gone)
        self.assertIn("chiffre d'affaires", gone["intelaka"].lower())
        self.assertNotIn("Intelaka", names(r["eligible"] + r["to_confirm"]))

    def test_an_ineligible_programme_is_never_ranked(self):
        r = self.rank("amount", prof={**SMALL, "sector": "real_estate"})
        self.assertNotIn("Intelaka", names(r["eligible"] + r["to_confirm"]))

    def test_the_goal_decides_which_programmes_are_considered(self):
        r = self.rank("amount", goal={"goal": "consulting", "cost_mdh": 0.5, "need_mdh": 0.2}, prof=SMALL)
        got = names(r["eligible"] + r["to_confirm"] + r["excluded"])
        self.assertTrue(all("Pact" in n or "PACT" in n or "Maroc" in n for n in got), got)

    def test_a_passed_window_leaves_the_programme_out(self):
        goal = {"goal": "hiring", "cost_mdh": 1, "need_mdh": 0.5, "jobs": 3}
        prof = {"legal_status": "sarl", "company_age_years": 1, "company_creation_year": 2025, "employees": 3, "cnss_registered": True}
        before = G.rank_routes(goal, prof, "cost", today=date(2026, 12, 21))
        after = G.rank_routes(goal, prof, "cost", today=date(2027, 1, 2))
        self.assertIn("Tahfiz (ANAPEC)", names(before["eligible"] + before["to_confirm"]))
        self.assertNotIn("Tahfiz (ANAPEC)", names(after["eligible"] + after["to_confirm"]))
        self.assertIn("échéance dépassée", " ".join(e["reason"] for e in after["excluded"]))

    def test_tax_relief_is_not_shown_as_a_sum_of_money(self):
        goal = {"goal": "hiring", "cost_mdh": 1, "need_mdh": 0.5, "jobs": 3}
        r = G.rank_routes(goal, {"legal_status": "sarl", "company_age_years": 1, "company_creation_year": 2025,
                                 "employees": 3, "cnss_registered": True}, "amount", today=TODAY)
        tah = next(x for x in r["eligible"] + r["to_confirm"] if x["ids"] == ["tahfiz_anapec"])
        self.assertIsNone(tah["amount"])


class TestAmounts(unittest.TestCase):
    def amount(self, pid, goal, prof=None):
        prog = next(p for p in elig.load_kb()["programs"] if p["id"] == pid)
        return G.amount_for(pid, prog, goal, G.build_profile(goal, prof))[0]

    def test_grants_are_a_share_of_the_cost_up_to_the_ceiling(self):
        g = {"goal": "innovation", "cost_mdh": 1.0, "need_mdh": 0.4}
        self.assertAlmostEqual(self.amount("tech_start", g), 0.2)                       # 80% of 1 MDH, capped at 200,000
        self.assertAlmostEqual(self.amount("tech_start", g, {"has_patent": True}), 0.4)  # patent: cap 400,000
        self.assertAlmostEqual(self.amount("tech_start", {"goal": "innovation", "cost_mdh": 0.1, "need_mdh": 0.05}), 0.08)
        self.assertAlmostEqual(self.amount("mdm_invest", {"goal": "equipment", "cost_mdh": 100, "need_mdh": 50}), 5.0)
        self.assertAlmostEqual(self.amount("mdm_invest", {"goal": "equipment", "cost_mdh": 2, "need_mdh": 1}), 0.2)

    def test_a_guarantee_is_turned_into_the_credit_it_helps_secure(self):
        g = {"goal": "equipment", "cost_mdh": 5, "need_mdh": 4}
        self.assertAlmostEqual(self.amount("intelaka", g), 1.2 / 0.8)
        self.assertAlmostEqual(self.amount("intelaka", g, {"sex": "F"}), 1.2 / 0.85)      # women: 85%
        self.assertAlmostEqual(self.amount("damane_express", g), 2.0 / 0.75)

    def test_nothing_exceeds_what_is_needed_or_the_cost(self):
        g = {"goal": "equipment", "cost_mdh": 0.2, "need_mdh": 0.1}
        for pid in ("intelaka", "damane_express", "ilayki_invest", "tech_boost", "start_tpe"):
            v = self.amount(pid, g)
            self.assertLessEqual(v, 0.2 + 1e-9, pid)


class TestCombinations(unittest.TestCase):
    big = {"goal": "expansion", "cost_mdh": 9.0, "need_mdh": 6.0}

    def test_a_sourced_combination_is_offered_and_capped_at_the_cost(self):
        r = G.rank_routes(self.big, SME, "amount", today=TODAY)
        combo = [x for x in r["eligible"] + r["to_confirm"] if x["kind"] == "combo"]
        self.assertEqual(len(combo), 1)
        self.assertEqual(set(combo[0]["ids"]), {"capaccess", "charte_tpme"})
        self.assertLessEqual(combo[0]["amount"], 9.0)
        self.assertIn("source", " ".join(combo[0]["reasons"]))

    def test_programmes_without_a_sourced_rule_are_never_combined(self):
        r = G.rank_routes({"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}, SMALL, "amount", today=TODAY)
        for x in r["eligible"] + r["to_confirm"]:
            self.assertLessEqual(len(x["ids"]), 2)
            if len(x["ids"]) == 2:
                self.assertIn(set(x["ids"]), [{c["a"], c["b"]} for c in G.COMBINATIONS])

    def test_start_tpe_is_offered_with_intelaka_and_not_alone(self):
        prof = {"legal_status": "sarl", "company_age_years": 2, "annual_turnover_mdh": 0.8, "sector": "crafts", "age": 30, "sex": "M"}
        r = G.rank_routes({"goal": "working_capital", "cost_mdh": 0.3, "need_mdh": 0.2}, prof, "cost", today=TODAY)
        allr = r["eligible"] + r["to_confirm"]
        self.assertTrue(any(set(x["ids"]) == {"intelaka", "start_tpe"} for x in allr))
        self.assertFalse(any(x["ids"] == ["start_tpe"] for x in allr))

    def test_start_tpe_alone_is_flagged_when_intelaka_is_not_available(self):
        prof = {"legal_status": "sarl", "company_age_years": 8, "annual_turnover_mdh": 0.8, "sector": "crafts"}      # too old for Intelak
        r = G.rank_routes({"goal": "working_capital", "cost_mdh": 0.3, "need_mdh": 0.2}, prof, "cost", today=TODAY)
        solo = [x for x in r["eligible"] + r["to_confirm"] if x["ids"] == ["start_tpe"]]
        for x in solo:
            self.assertNotEqual(x["verdict"], "eligible")
            self.assertIn("préalable", " ".join(x["reasons"]))


class TestOutputs(unittest.TestCase):
    def test_profile_has_the_goal_values(self):
        p = G.build_profile({"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.5}, {"age": 30})
        self.assertEqual((p["project_cost_mdh"], p["amount_needed_mdh"], p["own_contribution_pct"], p["purpose"]), (2.0, 1.5, 25.0, "equipment"))
        self.assertEqual(p["age"], 30)

    def test_the_profile_the_page_hands_over_is_accepted_by_the_schema(self):
        from agents import schema
        r = G.rank_routes({"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}, SMALL, "amount", today=TODAY)
        ok, bad = schema.coerce_many({k: v for k, v in r["profile"].items() if k in schema.BY_KEY})
        self.assertFalse(bad, bad)
        self.assertEqual(ok["purpose"], "equipment")

    def test_the_email_draft_has_the_route_and_documents_and_no_identity(self):
        goal = {"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}
        r = G.rank_routes(goal, {**SMALL, "cin": "AB123456", "first_name": "Zed"}, "amount", today=TODAY)
        subj, body = G.email_draft(goal, r, r["eligible"][0])
        self.assertIn(r["eligible"][0]["name"], subj)
        self.assertIn("Documents à réunir", body)
        self.assertIn("Confirmez les conditions", body)
        self.assertNotIn("AB123456", body)
        self.assertNotIn("Zed", body)

    def test_the_checklist_lists_official_documents_first(self):
        r = G.rank_routes({"goal": "hiring", "cost_mdh": 1, "need_mdh": 0.5, "jobs": 3},
                          {"legal_status": "sarl", "company_age_years": 1, "company_creation_year": 2025, "employees": 3, "cnss_registered": True},
                          "cost", today=TODAY)
        route = next(x for x in r["eligible"] + r["to_confirm"] if x["ids"] == ["tahfiz_anapec"])
        order = {"official": 0, "partner_or_secondary": 1, "typical": 2}
        ranks = [order[d["confidence"]] for d in G.checklist(route)]
        self.assertEqual(ranks, sorted(ranks))


if __name__ == "__main__":
    unittest.main()


class TestWizardQuestions(unittest.TestCase):
    goal = {"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}
    base = {"legal_status": "sarl", "company_age_years": 2, "annual_turnover_mdh": 1.5}

    def askable(self):
        from agents import schema
        return set(schema.BY_KEY)

    def test_the_first_question_is_the_one_that_settles_the_most_programmes(self):
        f, n = G.next_question(self.goal, self.base, (), self.askable(), today=TODAY)
        self.assertEqual(f, "sector")
        self.assertGreaterEqual(n, 2)

    def test_a_question_is_never_asked_twice(self):
        asked, prof, seen = set(), dict(self.base), []
        for _ in range(30):
            q = G.next_question(self.goal, prof, asked, self.askable(), today=TODAY)
            if q is None:
                break
            self.assertNotIn(q[0], seen)
            seen.append(q[0])
            asked.add(q[0])                                    # skipped
        else:
            self.fail("the questions never ended")
        self.assertTrue(seen)

    def test_an_answered_field_is_not_asked(self):
        q = G.next_question(self.goal, {**self.base, "sector": "industry"}, (), self.askable(), today=TODAY)
        self.assertNotEqual(q[0], "sector")

    def test_only_fields_the_profile_knows_are_asked(self):
        asked, prof = set(), dict(self.base)
        for _ in range(30):
            q = G.next_question(self.goal, prof, asked, self.askable(), today=TODAY)
            if q is None:
                break
            self.assertIn(q[0], self.askable())
            asked.add(q[0])

    def test_a_ruled_out_programme_stops_generating_questions(self):
        keep, out = G.candidates(self.goal, {**self.base, "sector": "real_estate"}, today=TODAY)
        self.assertNotIn("intelaka", keep)
        self.assertIn("intelaka", {o["program_id"] for o in out})

    def test_benefit_questions_come_after_the_rule_questions(self):
        asked, order = set(), []
        for _ in range(30):
            q = G.next_question({"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}, self.base, asked, self.askable(), today=TODAY)
            if q is None:
                break
            order.append(q[0])
            asked.add(q[0])
        if "province" in order and "sector" in order:
            self.assertLess(order.index("sector"), order.index("province"))


class TestFrenchAndEnglish(unittest.TestCase):
    goal = {"goal": "equipment", "cost_mdh": 2.0, "need_mdh": 1.6}

    def test_both_languages_give_the_same_routes_in_the_same_order(self):
        fr = G.rank_routes(self.goal, SMALL, "amount", today=TODAY, lang="fr")
        en = G.rank_routes(self.goal, SMALL, "amount", today=TODAY, lang="en")
        self.assertEqual([r["ids"] for r in fr["eligible"]], [r["ids"] for r in en["eligible"]])
        self.assertEqual([r["ids"] for r in fr["to_confirm"]], [r["ids"] for r in en["to_confirm"]])

    def test_english_is_still_available(self):
        en = G.rank_routes(self.goal, SMALL, "amount", today=TODAY, lang="en")
        self.assertIn("Processing time not published", " ".join(r["time"] for r in en["eligible"] + en["to_confirm"]))
        subj, body = G.email_draft(self.goal, en, en["eligible"][0])
        self.assertIn("Documents to gather", body)

    def test_unknown_language_is_refused(self):
        with self.assertRaises(ValueError):
            G.rank_routes(self.goal, SMALL, "amount", today=TODAY, lang="de")

    def test_every_rule_text_in_the_kb_has_a_french_version(self):
        import json
        kb = json.loads((G.Path(G.__file__).parent / "programs.json").read_text(encoding="utf-8"))
        fr = G.fr_texts()["rules"]
        missing = [r["text"] for p in kb["programs"] for r in p["eligibility_rules"] if r["text"] not in fr]
        self.assertFalse(missing, missing)

    def test_every_profile_field_has_a_french_name(self):
        from agents import schema
        self.assertFalse([k for k in schema.BY_KEY if k not in G.fr_texts()["fields"]])

    def test_the_tamwil_moumtaz_notice_is_on_the_merged_programmes(self):
        for pid in ("ilayki_invest", "mdm_invest", "green_invest"):
            self.assertIn("Tamwil Moumtaz", G.NOTES[pid]["fr"])
            self.assertIn("Tamwil Moumtaz", G.NOTES[pid]["en"])

    def test_every_published_time_names_its_source(self):
        seen = 0
        for crit in ("speed", "amount"):
            r = G.rank_routes(self.goal, SMALL, crit, today=TODAY)
            for x in r["eligible"] + r["to_confirm"]:
                if x["days"] is not None:
                    seen += 1
                    self.assertIn("(source : ", x["time"], x["name"])
        self.assertTrue(seen)
        self.assertFalse([pid for pid, m in G.MONEY.items() if {"days", "time", "time_src"} & set(m)])      # plus de seconde source : programs.json seul

    def test_charte_tpme_cautions_appear_when_both_programmes_are_on_the_list(self):
        r = G.rank_routes({"goal": "equipment", "cost_mdh": 9.0, "need_mdh": 6.0}, SME, "amount", today=TODAY)
        allr = r["eligible"] + r["to_confirm"]
        charte = [x for x in allr if x["ids"] == ["charte_tpme"]]
        for x in charte:
            self.assertIn("art. 19", " ".join(x["reasons"]))
