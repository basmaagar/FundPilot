"""Type de financement : la donnée, le badge et le filtre (python -m unittest kb.test_types)."""
import copy
import unittest
from datetime import date
from unittest import mock

from kb import eligibility as elig
from kb import financement as fin
from kb import goal as G
from services import goal as sgoal
from services import texts

KB = elig.load_kb()
TODAY = date(2026, 12, 29)


def new_kb(kind):
    """La base, plus une fiche d'un autre type : la copie d'une fiche existante sous un autre nom."""
    kb = copy.deepcopy(KB)
    p = copy.deepcopy(next(x for x in kb["programs"] if x["id"] == "indh_entrepreneurship"))
    p.update(id="nouveau", name="Nouveau", name_fr="Nouveau", type_principal=kind, type_secondaire=None)
    kb["programs"].append(p)
    return kb


def screen(kb):
    """L'écran Piste tel que l'API le donne, pour une société qui achète des équipements."""
    ss = {}
    with mock.patch.object(sgoal, "KB", kb), mock.patch.dict(G.FITS, nouveau={"equipment"}), mock.patch.dict(G.MONEY, nouveau=G.MONEY["indh_entrepreneurship"]):
        for action, data in (("choose", {"value": "equipment"}), ("status", {"value": "sarl"}), ("numbers", {"cost": 2_000_000, "own": 400_000, "age_co": 2, "turn": 1_500_000}),
                             ("criterion", {"value": "amount"}), ("results", {})):
            sgoal.act(ss, action, data)
        return sgoal.view(ss)["result"]


class TestData(unittest.TestCase):
    def test_every_type_is_known_and_has_an_official_dated_source(self):
        src = {s["id"]: s for s in KB["sources"]}
        for p in KB["programs"]:
            for t in fin.types_of(p):
                self.assertIn(t, fin.TYPES, p["id"])
            self.assertTrue(src[p["type_source"]]["reliability"].startswith("official"), p["id"])
            self.assertRegex(p["type_checked_on"], r"^\d{4}-\d{2}-\d{2}$")

    def test_an_unsettled_type_stays_empty_and_says_why(self):
        empty = [p for p in KB["programs"] if p["type_principal"] is None]
        self.assertEqual([p["id"] for p in empty], ["tahfiz_anapec"])
        card = texts.program_card(elig.evaluate(empty[0], {}), {})
        self.assertEqual(card["types"], [])
        self.assertTrue(card["type_note"])


class TestFilter(unittest.TestCase):
    def test_a_new_type_adds_its_filter_and_removing_it_takes_the_filter_away(self):
        for kind in ("concours", "fonds_propres"):
            self.assertNotIn(kind, [t["value"] for t in screen(KB)["types"]])
            self.assertIn({"value": kind, "label": fin.label(kind), "count": 1}, screen(new_kb(kind))["types"])
            self.assertNotIn(kind, [t["value"] for t in screen(KB)["types"]])

    def test_each_count_is_the_number_of_cards_it_shows(self):
        r = screen(KB)
        cards = [[t["value"] for t in x["types"]] for x in r["routes"] + r["excluded"]]
        self.assertTrue(r["types"])
        for t in r["types"]:
            self.assertGreater(t["count"], 0)
            self.assertEqual(t["count"], sum(t["value"] in c for c in cards), t)
        self.assertEqual({t["value"] for t in r["types"]}, {x for c in cards for x in c})

    def test_no_card_gives_no_filter(self):
        self.assertEqual(fin.facets([]), [])
        self.assertEqual(fin.facets([[], []]), [])

    def test_a_combination_carries_the_types_of_its_parts(self):
        r = G.rank_routes({"goal": "working_capital", "cost_mdh": 0.3, "need_mdh": 0.2}, {}, "cost", KB, TODAY)
        combo = next(x for x in r["eligible"] + r["to_confirm"] if x["ids"] == ["intelaka", "start_tpe"])
        self.assertEqual(combo["types"], ["garantie", "pret_honneur"])

    def test_the_type_never_changes_the_verdict(self):
        for kind in (None, *fin.TYPES):
            kb = new_kb(kind)
            a, b = (elig.evaluate(next(p for p in kb["programs"] if p["id"] == i), {"age": 30}) for i in ("nouveau", "indh_entrepreneurship"))
            self.assertEqual(a["verdict"], b["verdict"])


if __name__ == "__main__":
    unittest.main()
