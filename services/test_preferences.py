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
        for k in ("besoin", "autres", "band"):
            ss["w"].pop(k, None)
        self.assertTrue(result(copy.deepcopy(ss))["routes"])


if __name__ == "__main__":
    unittest.main()
