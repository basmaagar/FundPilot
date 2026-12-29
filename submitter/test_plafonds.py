"""Partie C, plafonds de dépense : chaque plafond atteint, l'arrêt propre, le relais des règles et l'absence de reprise d'elle-même. Aucun vrai modèle.

    python -m unittest submitter.test_plafonds"""
import io
import json
import os
import unittest
from unittest import mock

for _k in ("GEMINI_API_KEYS", "GEMINI_API_KEY", "GOOGLE_API_KEY", "FUNDPILOT_N8N_WEBHOOK_URL", "FUNDPILOT_N8N_RECEIPT_URL", "FUNDPILOT_N8N_SECRET", "FUNDPILOT_SMTP_HOST"):
    os.environ[_k] = ""

from rag import gemini
from submitter import test_submitter as T
from submitter.agent import run_agent
from submitter.plafonds import VARIABLES, Compteur, PlafondAtteint, Plafonds
from submitter.policy import FailoverPolicy, GeminiPolicy
from submitter.test_injection import FauxModele, appel
from submitter.test_injection import Faux as _Faux

BOUTON = {"ref": "r1", "kind": "button", "label": "Suivant"}
CHAMP = {"ref": "r2", "kind": "textbox", "label": "Nom"}
FICHIER = {"ref": "r3", "kind": "file", "label": "Copie de la CIN", "status": "Reçu : x"}


class Faux(_Faux):
    def __init__(self):
        super().__init__(BOUTON, CHAMP, FICHIER)
        self.connus, self.blocked, self.approve = set(), [], lambda s: True

    def read_receipt(self):
        return None


class Obstinee:
    """Une politique qui propose toujours la même chose."""
    def __init__(self, tool="click", **args):
        self.a, self.n = {"tool": tool, "args": args or {"ref": "r1"}}, 0

    def next(self, obs):
        self.n += 1
        return self.a


def aller(pol, **plafonds):
    facts, _ = T.unattended_facts("intelaka")
    portal = Faux()
    return portal, run_agent(pol, portal, facts, program="intelaka", max_errors=99, plafonds=Plafonds(**plafonds))


class TestReglages(unittest.TestCase):
    def test_low_defaults_that_the_environment_can_change(self):
        with mock.patch.dict(os.environ, {v: "" for v in VARIABLES.values()}):
            self.assertEqual(Plafonds.depuis_env(), Plafonds(90, 600, 80, 300_000, 5, 25))
            self.assertEqual((Plafonds.depuis_env(10).etapes, Plafonds.depuis_env(500).etapes), (10, 90))
        with mock.patch.dict(os.environ, {"FUNDPILOT_MAX_ETAPES": "200", "FUNDPILOT_MAX_JETONS": "0", "FUNDPILOT_MAX_APPELS_MODELE": "beaucoup", "FUNDPILOT_MAX_FICHIERS": "-3"}):
            p = Plafonds.depuis_env()
        self.assertEqual((p.etapes, p.jetons, p.appels, p.fichiers), (200, 300_000, 80, 25))       # une valeur invalide ne lève aucun plafond


class TestArretPropre(unittest.TestCase):
    def arret(self, res, nom):
        self.assertEqual(res["plafond"], nom)
        self.assertRegex(res["summary"], r"plafond de \d+ .* est atteint, l'agent s'est arrêté\. Rien n'a été envoyé")
        notes = [t for t in res["trace"] if t["type"] == "plafond_atteint"]
        self.assertEqual([(t["cible"], t["resultat"]) for t in notes], [(nom, "arret")])
        self.assertEqual(set(res["etat"]), {"etapes", "duree_s", "appels", "jetons", "fichiers"})
        self.assertLessEqual(set(res["etat"]), set(notes[0]["detail"]))

    def test_steps(self):
        portal, res = aller(Obstinee(), etapes=7)
        self.arret(res, "etapes")
        self.assertEqual((res["status"], len(portal.fait)), ("step_limit", 7))

    def test_files(self):
        portal, res = aller(Obstinee("upload", ref="r3", document="cin_copy"), fichiers=3)
        self.arret(res, "fichiers")
        self.assertEqual(len(portal.fait), 3)

    def test_attempts_on_one_step(self):
        portal, res = aller(Obstinee("fill", ref="r2", value="INVENTÉ", source=["identite.nom"]), tentatives=4)
        self.arret(res, "tentatives")
        self.assertEqual((res["errors"], portal.fait), (4, []))

    def test_time_does_not_count_the_person(self):
        t = [0.0]
        c = Compteur(Plafonds(duree_s=10), horloge=lambda: t[0])
        with c.pause():
            t[0] += 1000
        c.etape()
        t[0] += 11
        with self.assertRaises(PlafondAtteint):
            c.etape()

    def test_time_stops_the_run(self):
        t = [0.0]

        def horloge():
            t[0] += 1
            return t[0]
        with mock.patch.object(Compteur.__init__, "__defaults__", (None, None, horloge)):
            _, res = aller(Obstinee(), duree_s=20)
        self.arret(res, "duree_s")

    def test_a_stopped_counter_never_starts_again(self):
        c = Compteur(Plafonds(etapes=1))
        c.etape()
        for f in (c.etape, c.verifier, lambda: c.avant_appel(1), c.etape):
            with self.assertRaises(PlafondAtteint):
                f()

    def test_the_page_receives_the_reason_in_french(self):
        """Le processus de l'agent, jusqu'au message que lit la page."""
        from dossier import sample as S
        from submitter import worker
        srv = T.Server().__enter__()
        self.addCleanup(srv.__exit__)
        job = {"url": f"{srv.base}?today={T.TODAY}&captcha=off", "program": "intelaka", "policy": "rules", "identity": S.SAMPLE_IDENTITY, "profile": S.SAMPLE_PROFILE,
               "record": S.SAMPLE_RECORD, "files": {}, "answers": {}, "consent": True}
        out = io.BytesIO()
        with mock.patch.dict(os.environ, {"FUNDPILOT_MAX_ETAPES": "2", "FUNDPILOT_HEADLESS": "1"}):
            worker.main(io.BytesIO(json.dumps(job).encode() + b"\n"), out)
        res = json.loads(out.getvalue().splitlines()[-1])["result"]
        self.assertEqual((res["status"], res["plafond"]), ("stopped", "etapes"))
        self.assertIn("Le plafond de 2 étapes est atteint", res["summary"])


class TestQuotaDuModele(unittest.TestCase):
    """Au-delà du plafond d'appels ou de jetons, et en cas de 429, les règles prennent la suite."""

    def relais(self, transport, **plafonds):
        facts, _ = T.unattended_facts("intelaka")
        regles, bascules = Obstinee("finish", outcome="cannot_continue", summary="règles"), []
        pol = FailoverPolicy(GeminiPolicy(facts, "Intelaka", key="k", transport=transport, min_interval=0), regles, on_switch=bascules.append)
        res = run_agent(pol, Faux(), facts, program="intelaka", plafonds=Plafonds(**plafonds))
        self.assertEqual((res["summary"], res["plafond"], len(bascules)), ("règles", None, 1))
        return res

    def test_calls(self):
        m = FauxModele()
        res = self.relais(m, appels=3)
        self.assertEqual((len(m.corps), res["etat"]["appels"]), (3, 3))
        self.assertIn(("appels", "regles_seules"), [(t["cible"], t["resultat"]) for t in res["trace"] if t["type"] == "plafond_atteint"])

    def test_tokens_are_counted_before_the_call_leaves(self):
        m = FauxModele()
        res = self.relais(m, jetons=100)
        self.assertEqual((m.corps, res["etat"]["jetons"]), ([], 0))

    def test_tokens_reported_by_the_model(self):
        m = FauxModele()
        res = self.relais(lambda p, b: {**m(p, b), "usageMetadata": {"totalTokenCount": 50_000}}, jetons=120_000)
        self.assertEqual((len(m.corps), res["etat"]["jetons"]), (3, 150_000))

    def test_a_429(self):
        def quota(path, body):
            raise gemini.GeminiError("HTTP 429: quota exceeded")
        res = self.relais(quota)
        self.assertIn("HTTP 429", [t["detail"].get("erreur") for t in res["trace"] if t["type"] == "appel_modele"])

    def test_a_model_that_insists_leaves_the_run_to_the_rules(self):
        n = []

        def tetu(path, body):
            n.append(1)
            return appel("fill", {"ref": "r1", "source": "identite.cin"}) if len(n) % 2 else appel("read_page")
        self.relais(tetu, tentatives=2)

    def test_without_the_rules_the_run_stops(self):
        facts, _ = T.unattended_facts("intelaka")
        res = run_agent(GeminiPolicy(facts, "Intelaka", key="k", transport=FauxModele(), min_interval=0), Faux(), facts, program="intelaka", plafonds=Plafonds(appels=2))
        self.assertEqual((res["status"], res["plafond"]), ("plafond_atteint", "appels"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
