"""Un délai vient de la base, avec sa source et ce qu'il mesure ; aucun texte de l'interface n'en promet un, ni ne parle d'une lecture de la carte en ligne."""
import re
import unittest
from datetime import date
from pathlib import Path

from kb import eligibility as elig
from kb import financement as fin
from kb import goal as G

ROOT = Path(__file__).resolve().parent.parent
KB = elig.load_kb()
PROGS, SOURCES = {p["id"]: p for p in KB["programs"]}, {s["id"]: s for s in KB["sources"]}
TEXTS = [p for d, ext in (("web/src", "*.ts*"), ("web/src", "*.html"), ("pages", "*.py"), ("ui", "*.py")) for p in (ROOT / d).rglob(ext) if not p.name.startswith(("test_", "persist"))] \
    + [ROOT / "app.py", ROOT / "web/index.html", ROOT / "storage/vault.py", ROOT / "storage/handoff.py", ROOT / "services/goal.py", ROOT / "services/identity.py"]
# (persist.py n'affiche rien : ses 12 heures sont la durée de garde de la session)
# un nombre écrit dans le texte, suivi d'une unité de temps longue ; « ~${d.days} jours » (valeur de la base) ne correspond pas
PROMISE = re.compile(r"\b(?:\d+|une?|deux|trois|quinze)\s*(?:jours?|heures?|semaines?|days?|hours?|weeks?)\b|\b(?:24|48|72)\s?h\b", re.I)


class TestDelays(unittest.TestCase):
    def test_a_delay_says_what_it_measures_and_cites_its_source(self):
        shown = {pid: fin.delai(p, SOURCES) for pid, p in PROGS.items() if p.get("delai")}
        self.assertTrue(shown)
        for pid, d in shown.items():
            self.assertIn(fin.jour(SOURCES[PROGS[pid]["delai"]["source"]]["date"]), d["long"], pid)
            if d["days"]:
                self.assertRegex(d["text"], r"^\w.{15,} : ~\d+ jours$", pid)
            else:
                self.assertIsNone(d["text"], pid)
        self.assertEqual(shown["damane_express"]["text"], "réponse de Tamwilcom à la banque : ~2 jours")
        self.assertIsNone(fin.delai(PROGS["green_invest"], SOURCES))

    def test_an_internal_step_is_never_followed_as_an_answer_to_the_applicant(self):
        for pid, p in PROGS.items():
            d = p.get("delai") or {}
            own = (d.get("days"), d.get("source")) if d.get("au_demandeur") else (None, None)
            self.assertEqual((p.get("response_delay_days"), p.get("response_delay_source")), own, pid)
        self.assertNotIn("response_delay_days", PROGS["damane_express"])

    def test_the_routes_show_the_delays_of_the_base_and_no_other(self):
        n = 0
        for goal in G.GOALS:
            r = G.rank_routes({"goal": goal, "cost_mdh": 5, "need_mdh": 4}, {}, "speed", KB, date(2026, 12, 30))
            for x in r["eligible"] + r["to_confirm"]:
                want = [fin.delai(p, SOURCES)["text"] for p in x["programs"] if (p.get("delai") or {}).get("days")]
                self.assertEqual([t.split(" : ", 1)[1] if len(x["programs"]) > 1 else t for t in x["delais"]], want, x["name"])
                n += len(want)
        self.assertTrue(n)


class TestTexts(unittest.TestCase):
    def test_the_interface_never_mentions_an_online_reading_help(self):
        for p in TEXTS:
            self.assertNotRegex(p.read_text(encoding="utf-8"), re.compile(r"aide en ligne", re.I), str(p))

    def test_the_interface_promises_no_delay_of_its_own(self):
        """Un délai chiffré n'est jamais écrit à la main : il vient de programs.json, avec sa source."""
        self.assertTrue(PROMISE.search("réponse sous 48 h") and PROMISE.search("réponse en deux semaines") and not PROMISE.search("~${d.days} jours"))
        for p in TEXTS:
            hits = [m.group(0) for line in p.read_text(encoding="utf-8").splitlines() for m in PROMISE.finditer(line)]
            self.assertEqual(hits, [], str(p))


if __name__ == "__main__":
    unittest.main()
