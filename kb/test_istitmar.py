"""Les deux fiches Istitmar de Maroc PME (python -m unittest kb.test_istitmar). Pages lues le 29 décembre 2026."""
import json
import unittest
from datetime import date
from pathlib import Path

from dossier import support
from kb import documents as D
from kb import eligibility as elig
from kb import goal as G

KB = elig.load_kb()
P = {p["id"]: p for p in KB["programs"]}
OK = {"istitmar_tpe": {"legal_status": "sarl", "sector": "industry", "annual_turnover_mdh": 6, "own_contribution_pct": 10},
      "istitmar_pme": {"legal_status": "sa", "sector": "industry", "annual_turnover_mdh": 60, "own_contribution_pct": 20}}
TODAY = date(2026, 12, 29)


def verdict(pid, **changes):
    p = {k: v for k, v in {**OK[pid], **changes}.items() if v is not None}
    return elig.evaluate(P[pid], p)["verdict"]


class TestRules(unittest.TestCase):
    def test_the_published_conditions_give_eligible(self):
        for pid in OK:
            self.assertEqual(verdict(pid), "eligible", pid)

    def test_each_condition_is_checked(self):
        for pid, changes in (("istitmar_tpe", {"annual_turnover_mdh": 10.5}), ("istitmar_pme", {"annual_turnover_mdh": 9.9}), ("istitmar_pme", {"annual_turnover_mdh": 201}),
                             ("istitmar_tpe", {"own_contribution_pct": 9}), ("istitmar_pme", {"own_contribution_pct": 19}),
                             ("istitmar_tpe", {"sector": "commerce"}), ("istitmar_pme", {"sector": "tourism"})):
            self.assertEqual(verdict(pid, **changes), "ineligible", (pid, changes))

    def test_the_limits_themselves_are_accepted(self):
        for pid, t in (("istitmar_tpe", 10), ("istitmar_pme", 10), ("istitmar_pme", 200)):
            self.assertEqual(verdict(pid, annual_turnover_mdh=t), "eligible", (pid, t))

    def test_a_missing_answer_is_to_confirm_never_ineligible(self):
        for pid in OK:
            for k in OK[pid]:
                self.assertEqual(verdict(pid, **{k: None}), "unknown", (pid, k))

    def test_a_person_is_never_eligible(self):
        for pid in OK:
            for legal in ("personne_physique", "auto_entrepreneur", "cooperative", "association"):
                self.assertEqual(verdict(pid, legal_status=legal), "unknown", (pid, legal))

    def test_a_mixed_sector_is_to_confirm(self):
        for pid in OK:
            self.assertEqual(verdict(pid, sector="agri_food"), "unknown", pid)

    def test_a_turnover_bracket_is_enough(self):
        band = lambda pid, b: verdict(pid, annual_turnover_mdh=None, turnover_band=b)
        self.assertEqual([band("istitmar_tpe", b) for b in ("lt_1", "1_10", "10_200", "gt_500")], ["eligible", "eligible", "ineligible", "ineligible"])
        self.assertEqual([band("istitmar_pme", b) for b in ("lt_1", "1_10", "10_200", "gt_500")], ["ineligible", "ineligible", "eligible", "ineligible"])


class TestAmounts(unittest.TestCase):
    def test_the_premium_follows_the_rate_and_the_ceiling(self):
        for pid, cost, want in (("istitmar_tpe", 2, 0.6), ("istitmar_tpe", 20, 2.0), ("istitmar_pme", 10, 2.0), ("istitmar_pme", 100, 10.0)):
            self.assertAlmostEqual(G.amount_for(pid, P[pid], {"goal": "equipment", "cost_mdh": cost, "need_mdh": cost * .8}, {})[0], want, msg=(pid, cost))

    def test_the_route_says_what_is_left_to_the_operator(self):
        r = G.rank_routes({"goal": "equipment", "cost_mdh": 3, "need_mdh": 2}, {**OK["istitmar_tpe"], "sector": "agri_food"}, "amount", KB, TODAY)
        route = next(x for x in r["to_confirm"] if x["ids"] == ["istitmar_tpe"])
        self.assertTrue(any("Opérer dans l'industrie." in x for x in route["reasons"]), route["reasons"])

    def test_the_dossier_estimate_uses_the_same_figures(self):
        ctx = lambda cost, own: {"forecast": {"uses_total": cost, "loan": cost * .7, "own_share_pct": own}, "record": {}, "profile": {}, "identity": {}}
        self.assertEqual(support.estimate(P["istitmar_tpe"], ctx(1_000_000, 10))["amount"], 300_000)
        self.assertEqual(support.estimate(P["istitmar_pme"], ctx(100_000_000, 20))["amount"], 10_000_000)
        self.assertTrue(support.estimate(P["istitmar_pme"], ctx(1_000_000, 15))["checks"])


class TestCard(unittest.TestCase):
    def test_every_figure_comes_from_an_official_page_with_its_date(self):
        src = {s["id"]: s for s in KB["sources"]}
        for pid in OK:
            for r in P[pid]["eligibility_rules"]:
                s = src[r["source"]]
                self.assertEqual((s["reliability"], s["date"]), ("official_operator", "2026-12-29"))
                self.assertTrue(s["url"].startswith("https://marocpme.gov.ma/istitmar/"))

    def test_every_text_of_the_card_exists_in_french(self):
        for pid in OK:
            p, fr = P[pid], G.fr_texts()["programs"]
            self.assertEqual([t for t in [p["summary"], p["how_to_apply"], *p["terms"]] if t not in fr], [], pid)

    def test_the_documents_are_shown_as_usual_not_confirmed(self):
        for pid in OK:
            docs = {d["id"]: d for d in D.resolve(P[pid], {"legal_status": "sarl", "company_age_years": 3})}
            self.assertLessEqual({"statuts", "rc_extract", "fiscal_identifiers"}, set(docs))
            self.assertEqual({d["confidence"] for d in docs.values()}, {"typical"})
            person = {d["id"] for d in D.resolve(P[pid], {"legal_status": "personne_physique"})}
            self.assertFalse({"statuts", "rc_extract"} & person)

    def test_portal_agent_and_dossier_know_every_programme(self):
        from submitter import needs, policy, run
        ids = set(P)
        self.assertEqual(ids, set(run.PROGRAM_TEXT))
        self.assertEqual(ids, set(policy.PROGRAM_WORDS))
        self.assertEqual(ids, set(needs.PROGRAM_KEYS))
        portal = (Path(__file__).resolve().parent.parent / "portal" / "fields.js").read_text(encoding="utf-8")
        for pid in ids:
            self.assertIn(f"id: '{pid}'", portal)

    def test_the_chunks_are_up_to_date(self):
        got = {json.loads(x)["program_id"] for x in (Path(__file__).parent / "chunks.jsonl").read_text(encoding="utf-8").splitlines()}
        self.assertEqual(got, set(P))


if __name__ == "__main__":
    unittest.main()
