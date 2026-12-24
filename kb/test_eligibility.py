import unittest
from eligibility import evaluate_all, load_kb, derive
KB = load_kb()
def verdicts(p): return {r["program_id"]: r for r in evaluate_all(p, KB)}
CHARTE_OK = {"annual_turnover_mdh": 15, "company_age_years": 8, "project_cost_mdh": 6, "own_contribution_pct": 30,
             "planned_stable_jobs": 10, "large_company_capital_pct": 0, "has_public_shareholder": False}
class T(unittest.TestCase):
    def test_young_woman_auto_entrepreneur(self):
        v = verdicts({"age": 27, "sex": "F", "legal_status": "auto_entrepreneur", "company_age_years": 1, "annual_turnover_mdh": 0.2,
                      "sector": "crafts", "amount_needed_mdh": 0.3, "has_received_public_support": False,
                      "employment_status": "self_employed", "priority_groups": ["young_woman"]})
        self.assertEqual(v["intelaka"]["verdict"], "eligible")
        self.assertIn("Guarantee rises from 80% to 85%.", v["intelaka"]["benefits"])
        self.assertEqual(v["indh_entrepreneurship"]["verdict"], "eligible")
        self.assertEqual(v["damane_express"]["verdict"], "eligible")
        self.assertIn("Guarantee rises from 75% to 80%.", v["damane_express"]["benefits"])
    def test_sarl_15mdh_turnover(self):
        v = verdicts({"age": 40, "sex": "M", "legal_status": "sarl", "sector": "industry", "amount_needed_mdh": 3,
                      "women_majority_capital": False, **CHARTE_OK})
        self.assertEqual(v["intelaka"]["verdict"], "ineligible")
        self.assertEqual(v["charte_tpme"]["verdict"], "eligible")
        self.assertEqual(v["ilayki_invest"]["verdict"], "ineligible")
    def test_excluded_sector(self):
        v = verdicts({"sector": "real_estate", "annual_turnover_mdh": 1, "company_age_years": 1, "amount_needed_mdh": 0.5})
        self.assertEqual(v["intelaka"]["verdict"], "ineligible")
        self.assertEqual(v["damane_express"]["verdict"], "ineligible")
    def test_missing_data_is_unknown(self):
        self.assertEqual(verdicts({})["intelaka"]["verdict"], "unknown")
    def test_damane_express_ceiling_is_2_mdh(self):
        self.assertEqual(verdicts({"amount_needed_mdh": 1.5, "sector": "crafts", "legal_status": "sarl"})["damane_express"]["verdict"], "eligible")
        self.assertEqual(verdicts({"amount_needed_mdh": 2.5, "sector": "crafts", "legal_status": "sarl"})["damane_express"]["verdict"], "ineligible")
    def test_charte_job_ratio_is_1_5(self):
        base = {**CHARTE_OK, "planned_stable_jobs": 5, "project_cost_mdh": 10, "sector": "industry"}   # 0.5
        self.assertEqual(verdicts(base)["charte_tpme"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**base, "planned_stable_jobs": 14})["charte_tpme"]["verdict"], "ineligible")  # 1.4
        self.assertEqual(verdicts({**base, "planned_stable_jobs": 15})["charte_tpme"]["verdict"], "eligible")    # 1.5
    def test_ratio_between_1_and_1_5_depends_on_sector(self):
        p = {**CHARTE_OK, "project_cost_mdh": 10, "planned_stable_jobs": 12}              # 1.2, sector not given
        self.assertEqual(verdicts(p)["charte_tpme"]["verdict"], "unknown")
    def test_charte_tourism_ratio_1(self):
        p = {**CHARTE_OK, "project_cost_mdh": 10, "planned_stable_jobs": 10}              # ratio 1.0
        self.assertEqual(verdicts({**p, "sector": "industry"})["charte_tpme"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**p, "sector": "tourism"})["charte_tpme"]["verdict"], "eligible")
    def test_charte_turnover_and_new_firms(self):
        self.assertEqual(verdicts({**CHARTE_OK, "annual_turnover_mdh": 250})["charte_tpme"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**CHARTE_OK, "annual_turnover_mdh": 0.2, "company_age_years": 2})["charte_tpme"]["verdict"], "eligible")
        self.assertEqual(verdicts({**CHARTE_OK, "annual_turnover_mdh": 0.2, "company_age_years": 5})["charte_tpme"]["verdict"], "ineligible")
    def test_charte_investment_bounds(self):
        self.assertEqual(verdicts({**CHARTE_OK, "project_cost_mdh": 50, "planned_stable_jobs": 100})["charte_tpme"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**CHARTE_OK, "project_cost_mdh": 0.8, "planned_stable_jobs": 5})["charte_tpme"]["verdict"], "ineligible")
    def test_charte_ownership_conditions(self):
        self.assertEqual(verdicts({**CHARTE_OK, "large_company_capital_pct": 40})["charte_tpme"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**CHARTE_OK, "has_public_shareholder": True})["charte_tpme"]["verdict"], "ineligible")
    def test_territorial_premium_from_official_list(self):
        self.assertIn("Territorial premium of 15% (category B province or prefecture).", verdicts({**CHARTE_OK, "province": "Oujda-Angad"})["charte_tpme"]["benefits"])
        self.assertIn("Territorial premium of 10% (category A province or prefecture).", verdicts({**CHARTE_OK, "province": "Fès"})["charte_tpme"]["benefits"])
        self.assertFalse(any("Territorial" in b for b in verdicts({**CHARTE_OK, "province": "Casablanca"})["charte_tpme"]["benefits"]))
        self.assertEqual(derive({"province": "Casablanca"})["province_category"], "none")
    def test_job_premium_tiers(self):
        b = lambda jobs: verdicts({**CHARTE_OK, "project_cost_mdh": 10, "planned_stable_jobs": jobs})["charte_tpme"]["benefits"]
        self.assertIn("Stable job premium of 5% (job ratio from 2 up to 5).", b(30))
        self.assertIn("Stable job premium of 7% (job ratio above 5 up to 10).", b(60))
        self.assertIn("Stable job premium of 10% (job ratio above 10).", b(110))
    def test_startup_poc(self):
        v = verdicts({"is_innovative_startup": True, "stage": "poc_validated", "has_patent": True})
        self.assertEqual(v["tech_start"]["verdict"], "eligible")
        self.assertTrue(any("400,000" in b for b in v["tech_start"]["benefits"]))
    def test_idea_stage_startup_not_tech_start(self):
        self.assertEqual(verdicts({"is_innovative_startup": True, "stage": "idea"})["tech_start"]["verdict"], "ineligible")
    def test_indh_age(self):
        v = verdicts({"age": 50, "has_received_public_support": False, "employment_status": "unemployed"})
        self.assertEqual(v["indh_entrepreneurship"]["verdict"], "ineligible")
    def test_mdm_invest_is_premium_for_mre_or_returned(self):
        self.assertEqual(KB["programs"][[p["id"] for p in KB["programs"]].index("mdm_invest")]["instrument"], "investment_premium")
        base = {"project_cost_mdh": 4, "own_contribution_pct": 25}
        self.assertEqual(verdicts({**base, "residence_abroad": True})["mdm_invest"]["verdict"], "eligible")
        self.assertEqual(verdicts({**base, "residence_abroad": False, "returned_resident": True})["mdm_invest"]["verdict"], "eligible")
        self.assertEqual(verdicts({**base, "residence_abroad": False, "returned_resident": False})["mdm_invest"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**base, "own_contribution_pct": 15, "residence_abroad": True})["mdm_invest"]["verdict"], "ineligible")
    def test_unknown_lists_needed_fields(self):
        r = verdicts({"annual_turnover_mdh": 5})["charte_tpme"]
        needs = {n for x in r["unknown"] for n in x["needs"]}
        self.assertIn("project_cost_mdh", needs); self.assertIn("planned_stable_jobs", needs)
    def test_verification_status_is_reported(self):
        self.assertEqual(verdicts({})["intelaka"]["verification"], "verified_official")
        self.assertEqual(verdicts({})["ilayki_invest"]["verification"], "unconfirmed_on_operator_page")
    def test_capaccess_needs_a_mature_mid_size_company(self):
        base = {"annual_turnover_mdh": 40, "company_age_years": 6, "amount_needed_mdh": 5, "debt_ratio": 3}
        self.assertEqual(verdicts(base)["capaccess"]["verdict"], "eligible")
        self.assertEqual(verdicts({**base, "annual_turnover_mdh": 5})["capaccess"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**base, "company_age_years": 1})["capaccess"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**base, "amount_needed_mdh": 1})["capaccess"]["verdict"], "ineligible")
        self.assertEqual(verdicts({**base, "debt_ratio": 7})["capaccess"]["verdict"], "ineligible")
        nodebt = {k: v for k, v in base.items() if k != "debt_ratio"}
        r = verdicts(nodebt)["capaccess"]
        self.assertEqual(r["verdict"], "unknown")
        self.assertIn("debt_ratio", {n for x in r["unknown"] for n in x["needs"]})
    def test_start_tpe_and_green_invest(self):
        small = {"annual_turnover_mdh": 0.5, "company_age_years": 2, "amount_needed_mdh": 0.2}
        self.assertEqual(verdicts(small)["start_tpe"]["verdict"], "eligible")
        self.assertEqual(verdicts({**small, "amount_needed_mdh": 1})["start_tpe"]["verdict"], "ineligible")
        self.assertEqual(verdicts({"sector": "energy_green"})["green_invest"]["verdict"], "eligible")
        self.assertEqual(verdicts({"sector": "crafts"})["green_invest"]["verdict"], "ineligible")
        self.assertEqual(verdicts({})["green_invest"]["verification"], "unconfirmed_on_operator_page")
    def test_every_program_has_application_requirements(self):
        for pr in KB["programs"]:
            ar = pr["application_requirements"]
            self.assertIn(ar["documents_status"], ("published", "partly_published", "unpublished"), pr["id"])
            self.assertTrue(ar["ask_operator"] or ar["documents_status"] == "published", pr["id"])
    def test_email_only_with_an_official_source(self):
        src = {s["id"]: s for s in KB["sources"]}
        for pr in KB["programs"]:
            if pr["contact"].get("email"):
                self.assertTrue(src[pr["contact"]["email_source"]]["reliability"].startswith("official"), pr["id"])
    def test_intelak_rates_are_reported_but_flagged(self):
        terms = " ".join(next(pr for pr in KB["programs"] if pr["id"] == "intelaka")["terms"])
        self.assertIn("2% (urban)", terms); self.assertIn("NOT on the operator", terms)
if __name__ == "__main__": unittest.main()