"""Partie D, le journal branché sur l'agent : ce qui y entre, ce que l'écran y lit, et l'arrêt quand il ne peut pas être écrit.

    python -m unittest submitter.test_journal"""
import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from submitter import test_submitter as T              # vide aussi les clés, et place le journal dans un dossier temporaire
from agents import llm
from audit import ErreurJournal, Journal, lecture
from submitter import job as sjob
from submitter.agent import run_agent
from submitter.plafonds import Plafonds
from submitter.policy import FailoverPolicy, GeminiPolicy, rule_policy
from submitter.test_injection import FauxModele
from submitter.test_plafonds import Faux, Obstinee


class Panne:
    """Un journal qui cesse d'écrire après `n` évènements (disque plein)."""
    chemin, id_depot = None, "depot_" + "0" * 16

    def __init__(self, n):
        self.reste, self.ecrits = n, []

    def ajouter(self, type, acteur, cible="", resultat="", **detail):
        if not self.reste:
            raise ErreurJournal("journal d'audit indisponible (OperationalError)")
        self.reste -= 1
        self.ecrits.append((type, resultat))


class TestSansTrace(unittest.TestCase):
    def aller(self, journal, pol=None, **kw):
        facts, _ = T.unattended_facts("intelaka")
        portal = Faux()
        return portal, run_agent(pol or Obstinee(), portal, facts, program="intelaka", max_errors=99, journal=journal, **kw)

    def test_no_action_when_the_first_write_fails(self):
        portal, res = self.aller(Panne(0))
        self.assertEqual((portal.fait, res["status"]), ([], "journal_indisponible"))
        self.assertIn("Sans trace possible, il n'agit pas", res["summary"])

    def test_the_run_stops_at_the_first_failure(self):
        portal, res = self.aller(Panne(4))                      # deux clics : l'intention et le résultat de chacun
        self.assertEqual((len(portal.fait), res["status"]), (2, "journal_indisponible"))

    def test_the_model_is_not_called_and_the_rules_do_not_take_over(self):
        facts, _ = T.unattended_facts("intelaka")
        m, regles = FauxModele(), Obstinee()
        portal, res = self.aller(Panne(0), FailoverPolicy(GeminiPolicy(facts, "Intelaka", key="k", transport=m, min_interval=0), regles))
        self.assertEqual((m.corps, regles.n, portal.fait, res["status"]), ([], 0, [], "journal_indisponible"))

    def test_a_base_that_cannot_be_opened(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"FUNDPILOT_AUDIT_DB": d}):      # un dossier n'est pas une base
            portal, res = self.aller(None)
            self.assertEqual((portal.fait, res["status"]), ([], "journal_indisponible"))

    def test_the_chat_model_is_not_called_either(self):
        with mock.patch.object(llm, "_noter", side_effect=ErreurJournal("x")), mock.patch.object(llm.gemini, "generate") as g:
            self.assertIsNone(llm.GeminiLLM("k").write("bonjour"))
        g.assert_not_called()

    def test_a_chat_call_is_written_down_without_its_content(self):
        with mock.patch.object(llm.gemini, "generate", return_value="réponse secrète"):
            self.assertEqual(llm.GeminiLLM("k", model="modele-x").write("question secrète"), "réponse secrète")
        r = [r for r in lecture.evenements(type="appel_modele") if r["cible"] == "modele-x"]
        self.assertEqual([x["resultat"] for x in r], ["engage", "ok"])
        self.assertGreater(r[1]["detail"]["jetons"], 0)
        self.assertNotIn("secrète", json.dumps(r, ensure_ascii=False))


class TestReprise(unittest.TestCase):
    def test_a_stopped_submission_needs_a_new_decision(self):
        facts, _ = T.unattended_facts("intelaka")
        j = Journal()
        self.addCleanup(j.fermer)

        def aller(**kw):
            portal = Faux()
            return len(portal.fait), portal, run_agent(Obstinee(), portal, facts, program="intelaka", journal=j, plafonds=Plafonds(etapes=3), **kw)
        self.assertEqual(len(aller()[1].fait), 3)
        _, portal, res = aller()                                # personne n'a rien décidé
        self.assertEqual((portal.fait, res["plafond"]), ([], "etapes"))
        self.assertEqual(len(aller(reprise=True)[1].fait), 3)
        self.assertEqual(aller()[1].fait, [])                   # une décision vaut pour une seule reprise


class TestBranchement(T.Base):
    """Un vrai dépôt sur le portail local : tout y est, sans aucune donnée, et l'écran lit la base."""

    def test_a_whole_submission(self):
        facts, _ = T.unattended_facts("intelaka")
        j = Journal(valeurs=facts.sensibles)
        self.addCleanup(j.fermer)
        modele = FauxModele(lambda page: None)
        pol = FailoverPolicy(GeminiPolicy(facts, "Intelaka", key="k", transport=modele, min_interval=0, model="modele-y"), rule_policy(facts, "intelaka"))
        with T.Portal(f"{self.srv.base}?today={T.TODAY}&captcha=off", approve=lambda s: True) as portal:
            portal.page.evaluate("fetch('https://example.org/x?cin=AB123456').catch(() => 0)")
            res = run_agent(pol, portal, facts, program="intelaka", journal=j, plafonds=Plafonds(appels=12))
        self.assertEqual((res["status"], res["verified"]), ("submitted", True), res["summary"])
        lignes = lecture.evenements(j.id_depot)
        vus = {(r["type"], r["cible"], r["resultat"]) for r in lignes}
        for attendu in (("domaine_bloque", "example.org", "bloque"), ("appel_modele", "modele-y", "ok"), ("plafond_atteint", "appels", "regles_seules"),
                        ("consentement", "envoi_final", "accorde"), ("envoi", "127.0.0.1", "recu"), ("action_agent", "Numéro de CIN", "ok")):
            self.assertIn(attendu, vus)
        appel = next(r for r in lignes if r["type"] == "appel_modele" and r["resultat"] == "ok")
        self.assertEqual((set(appel["detail"]), appel["detail"]["jetons"]), ({"duree_ms", "jetons"}, 1000))
        self.assertLessEqual({"code", "modele", "utilisateur"}, {r["acteur"] for r in lignes})
        # aucune valeur du dossier
        tout = json.dumps(lignes, ensure_ascii=False)
        for k in ("identite.nom", "identite.prenom", "identite.cin", "identite.adresse", "contact.email", "contact.telephone", "projet.intitule", "entreprise.nom", "financement.montant_demande_mad"):
            self.assertNotIn(str(facts.get(k)), tout, k)
        # l'écran affiche exactement ce qu'il affichait
        from services.portal import _step
        self.assertEqual([_step(e) for e in lecture.etapes(j.id_depot)], [_step(e) for e in res["events"]])
        self.assertTrue(lecture.verifier_chaine().ok)

    def test_the_labels_of_every_programme_are_written_as_the_screen_shows_them(self):
        from audit.masque import Masque
        import re
        js = (T.PORTAL_DIR / "fields.js").read_text(encoding="utf-8")
        libelles = [t.replace("\\'", "'") for t in re.findall(r"'((?:[^'\\]|\\.)*)'", js) if " " in t]
        self.assertGreater(len(libelles), 150)
        m = Masque(T.facts_for(files={}).sensibles)
        exemples = re.compile(r"AB123456|\d{5,}|\d\d/\d\d/\d{4}")               # une aide qui cite un exemple de CIN, de date ou un montant n'est pas un libellé
        self.assertEqual([t for t in libelles if len(t) <= 300 and not exemples.search(t) and m.texte(t) != re.sub(r"\s+", " ", t).strip()], [])

    def test_the_page_reads_the_steps_from_the_base(self):
        with mock.patch.dict(os.environ, {"FUNDPILOT_HEADLESS": "1", "FUNDPILOT_MAX_ETAPES": "6"}):
            from dossier import sample as S
            d = sjob.start(f"{self.srv.base}?today={T.TODAY}&captcha=off", "intelaka", "rules", S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, S.SAMPLE_RECORD, {})
        try:
            fin = time.time() + 60
            while not sjob.state(d).get("result") and time.time() < fin:
                time.sleep(0.2)
            st, depot = sjob.state(d), sjob._JOBS[str(d)].depot
            self.assertEqual((st["result"] or {}).get("plafond"), "etapes", sjob.worker_log(d))
            self.assertEqual([e["i"] for e in st["events"]], list(range(1, 7)))
            self.assertEqual(sjob._JOBS[str(d)].state["events"], [])        # le tube du processus n'en porte plus
            self.assertIn(("lancement", "utilisateur"), {(r["cible"], r["acteur"]) for r in lecture.evenements(depot, "consentement")})
        finally:
            sjob.clean(d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
