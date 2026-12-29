"""Préférences de la page Piste : elles trient, elles ne décident jamais (python -m unittest services.test_preferences)."""
import copy
import unittest
from unittest import mock

from services import test_services  # noqa: F401 - d'abord : il neutralise les clés et n8n
from kb import eligibility as elig
from kb import financement as fin
from services import ServiceError
from services import goal

KB = elig.load_kb()
NUMBERS = {"cost": 2_000_000, "own": 400_000, "age_co": 2, "turn": 1_500_000}


def session(objective="equipment", **prefer):
    ss = {}
    for action, data in (("choose", {"value": objective}), ("status", {"value": "sarl"}), ("numbers", NUMBERS), ("criterion", {"value": "amount"}), ("results", {})):
        goal.act(ss, action, data)
    if prefer:
        goal.act(ss, "prefer", prefer)
    return ss


def result(ss):
    return goal.view(ss)["result"]


def shown(r):
    return [x["name"] for x in r["routes"]]


def kinds(route):
    return {t["value"] for t in route["types"]}


class TestBesoin(unittest.TestCase):
    def test_each_need_maps_to_its_types(self):
        self.assertEqual({k: v[2] for k, v in fin.BESOINS.items()},
                         {"financement_bancaire": ("pret", "garantie"), "subvention": ("subvention",), "accompagnement": ("appui_non_financier",), "pret_honneur": ("pret_honneur",)})
        for _, _, types in fin.BESOINS.values():
            self.assertLessEqual(set(types), set(fin.TYPES))

    def test_the_honour_loan_is_offered_only_when_a_programme_has_that_type(self):
        self.assertIn("pret_honneur", [b["value"] for b in fin.besoins(KB["programs"])])
        without = [p for p in KB["programs"] if "pret_honneur" not in fin.types_of(p)]
        self.assertEqual([b["value"] for b in fin.besoins(without)], ["financement_bancaire", "subvention", "accompagnement"])

    def test_the_matching_routes_come_first_and_the_others_stay_one_click_away(self):
        ss = session()
        everything = shown(result(ss))
        goal.act(ss, "prefer", {"besoin": "subvention"})
        r = result(ss)
        self.assertTrue(r["routes"])
        self.assertTrue(all("subvention" in kinds(x) for x in r["routes"]))
        self.assertEqual(r["besoin"]["others"], len(everything) - len(r["routes"]))
        goal.act(ss, "prefer", {"autres": True})
        opened = result(ss)
        self.assertEqual(shown(opened)[:len(r["routes"])], shown(r))
        self.assertEqual(sorted(shown(opened)), sorted(everything))          # rien n'est perdu
        goal.act(ss, "prefer", {"besoin": ""})
        self.assertEqual(shown(result(ss)), everything)

    def test_nothing_is_hidden_when_no_route_answers_the_need(self):
        ss = session()
        everything = shown(result(ss))
        with mock.patch.dict(fin.BESOINS, accompagnement=("Accompagnement", "Support", ("concours",))):      # un type sans aucune fiche
            goal.act(ss, "prefer", {"besoin": "accompagnement"})
            r = result(ss)
        self.assertFalse(r["besoin"]["matched"])
        self.assertEqual((shown(r), r["besoin"]["others"]), (everything, 0))

    def test_a_preference_never_changes_a_verdict_nor_the_excluded_list(self):
        ss = session()
        before = result(ss)
        verdicts = {x["name"]: x["eligible"] for x in before["routes"]}
        for b in fin.BESOINS:
            goal.act(ss, "prefer", {"besoin": b})
            goal.act(ss, "prefer", {"autres": True})
            after = result(ss)
            self.assertEqual({x["name"]: x["eligible"] for x in after["routes"]}, verdicts, b)
            self.assertEqual(after["excluded"], before["excluded"], b)

    def test_the_filters_count_only_what_is_shown(self):
        r = result(session(besoin="subvention"))
        for t in r["types"]:
            self.assertEqual(t["count"], sum(t["value"] in kinds(x) for x in r["routes"] + r["excluded"]))

    def test_the_kept_route_is_the_one_on_screen(self):
        ss = session(besoin="subvention")
        name = result(ss)["detail"]["name"]
        goal.act(ss, "continue", {})
        self.assertEqual(ss["goal_route"]["name"], name)

    def test_it_can_be_chosen_with_the_criterion_and_a_wrong_value_is_refused(self):
        ss = {}
        for action, data in (("choose", {"value": "equipment"}), ("status", {"value": "sarl"}), ("numbers", NUMBERS)):
            goal.act(ss, action, data)
        goal.act(ss, "prefer", {"besoin": "subvention"})
        self.assertEqual((goal.view(ss)["stage"], goal.view(ss)["besoin"]["value"]), ("priority", "subvention"))
        with self.assertRaises(ServiceError):
            goal.act(ss, "prefer", {"besoin": "loterie"})
        with self.assertRaises(ServiceError):
            goal.act({}, "prefer", {"besoin": "subvention"})

    def test_a_session_saved_before_the_preferences_still_opens(self):
        ss = session()
        for k in ("besoin", "duree", "autres", "band"):
            ss["w"].pop(k, None)
        self.assertTrue(result(copy.deepcopy(ss))["routes"])


class TestDuree(unittest.TestCase):
    def test_the_thresholds_leave_no_gap(self):
        self.assertEqual([v[:2] for v in fin.DUREES.values()], [(0, 12), (13, 84), (85, float("inf"))])

    def test_the_rank(self):
        for duration, wanted, rank in (((None, 84), "moyen", 0), ((None, 84), "long", 2), ((None, 144), "long", 0), ((None, 12), "court", 0), ((None, 12), "moyen", 2),
                                       ((24, 60), "court", 2), ((6, 36), "court", 0), ((6, 36), "moyen", 0), ((96, None), "long", 0), ((96, None), "moyen", 2),
                                       ((None, 84), "court", 1), ((None, 144), "moyen", 1),      # sans minimum publié, on ne tranche pas
                                       ((None, None), "court", 1), ((None, None), "long", 1), ((None, 84), None, 1)):
            self.assertEqual(fin.duration_rank(duration, wanted), rank, (duration, wanted))

    def test_the_text(self):
        self.assertEqual([fin.duration_text(d) for d in ((None, 84), (12, 60), (None, 18), (None, None))], ["jusqu'à 84 mois (7 ans)", "de 12 mois à 60 mois (5 ans)", "jusqu'à 18 mois", None])

    def order(self, wanted):
        ss = session("expansion", duree=wanted)
        return result(ss)

    def test_it_sorts_and_never_removes(self):
        plain = self.order("")
        for wanted in fin.DUREES:
            r = self.order(wanted)
            self.assertEqual(sorted(shown(r)), sorted(shown(plain)), wanted)
            self.assertEqual({x["name"]: x["eligible"] for x in r["routes"]}, {x["name"]: x["eligible"] for x in plain["routes"]})
            self.assertEqual([x["eligible"] for x in r["routes"]], sorted((x["eligible"] for x in r["routes"]), reverse=True))      # « admissible » reste devant

    def test_matching_then_unspecified_then_too_short(self):
        ss = {"w": {**session("expansion")["w"], "duree": "long"}}
        res, routes = goal._result(ss)
        for group in (res["eligible"], res["to_confirm"]):
            ranks = [fin.duration_rank(r["duration"], "long") for r in routes if r in group]
            self.assertEqual(ranks, sorted(ranks))

    def test_no_preference_keeps_the_chosen_order(self):
        ss = session("expansion")
        before = shown(result(ss))
        goal.act(ss, "prefer", {"duree": "moyen"})
        goal.act(ss, "prefer", {"duree": ""})
        self.assertEqual(shown(result(ss)), before)

    def test_a_credit_without_a_published_length_says_so(self):
        P = {p["id"]: p for p in KB["programs"]}
        from services import texts
        card = lambda pid: texts.program_card(elig.evaluate(P[pid], {}), {})
        self.assertEqual((card("intelaka")["credit"], card("intelaka")["duree"]), (True, None))
        self.assertEqual(card("capaccess")["duree"], "jusqu'à 144 mois (12 ans)")
        self.assertFalse(card("tech_start")["credit"])
        self.assertEqual(fin.duration_of(P["intelaka"], P["start_tpe"]), (None, None))      # un des deux crédits n'a pas de durée publiée
        self.assertEqual(fin.duration_of(P["capaccess"], P["charte_tpme"]), (None, 144))    # une prime n'a pas de durée

    def test_every_length_has_an_official_source_and_a_date(self):
        src = {s["id"]: s for s in KB["sources"]}
        for p in KB["programs"]:
            if p["duree_max_mois"] is not None or p["duree_min_mois"] is not None:
                self.assertTrue(src[p["duree_source"]]["reliability"].startswith("official"), p["id"])
                self.assertRegex(p["duree_checked_on"], r"^\d{4}-\d{2}-\d{2}$")

    def test_an_unknown_length_is_refused(self):
        with self.assertRaises(ServiceError):
            session(duree="eternelle")


class TestOuDeposer(unittest.TestCase):
    def test_every_place_is_sourced_or_empty(self):
        src = {s["id"]: s for s in KB["sources"]}
        empty = [p["id"] for p in KB["programs"] if p["ou_deposer"] is None]
        self.assertEqual(empty, ["ilayki_invest"])
        for p in KB["programs"]:
            w = fin.ou_deposer(p, src)
            if w:
                self.assertTrue(src[p["ou_deposer"]["source"]]["reliability"].startswith("official"), p["id"])
                self.assertTrue(w["text"] and w["source"]["url"].startswith("http"), p["id"])

    def test_the_open_route_says_where_for_each_programme(self):
        ss = session("expansion")
        r = result(ss)
        for i, x in enumerate(r["routes"]):
            goal.act(ss, "pick", {"value": i})
            places = result(ss)["detail"]["ou_deposer"]
            self.assertEqual(" + ".join(p["name"] for p in places), x["name"])

    def test_the_other_ways_are_sourced_and_promise_nothing(self):
        for lang in ("fr", "en"):
            ways = fin.autres_voies(KB, lang)
            self.assertEqual([w["id"] for w in ways], ["participatif", "investisseurs", "apport"])
            for w in ways:
                self.assertTrue(w["sources"])
                self.assertNotRegex(w["text"].lower(), r"garanti|guarantee|recommand|recommend|meilleur|best")
        self.assertIn("15-18", fin.autres_voies(KB)[0]["text"])
        self.assertIn("agréées", fin.autres_voies(KB)[0]["text"])

    def test_they_are_shown_even_when_no_programme_fits(self):
        r = result(session())
        self.assertEqual(len(r["autres_voies"]), 3)
        with mock.patch.object(goal, "_result", lambda ss: ({"eligible": [], "to_confirm": [], "excluded": [], "matched": True, "others": 0}, [])):
            self.assertEqual(len(result(session())["autres_voies"]), 3)


if __name__ == "__main__":
    unittest.main()
