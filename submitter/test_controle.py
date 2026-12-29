"""Le contrôle humain : la liste de ce qui part est exacte, l'accord ne vaut que pour elle, et « Arrêter » arrête vraiment.

    python -m unittest submitter.test_controle"""
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from submitter import test_submitter as T              # vide aussi les clés, et place le journal dans un dossier temporaire
from audit import ErreurJournal, Journal, lecture, nouvel_id
from dossier import sample as S, specimens as SP
from submitter import job as sjob
from submitter.famille import Famille
from submitter.agent import MAX_APPROBATIONS, run_agent
from submitter.policy import rule_policy
from submitter.releve import Releve, empreinte, meme

LU = """() => { const j = document.getElementById('receipt-json'); return j ? JSON.parse(j.textContent) : null; }"""


def actif(p):
    """Le processus peut-il encore agir ? Windows laisse un moment dans sa liste un processus déjà tué : son code de sortie dit la vérité."""
    if os.name != "nt" or not p.is_running():
        return p.is_running()
    import ctypes
    from ctypes import wintypes as w
    k, code = ctypes.WinDLL("kernel32"), w.DWORD()
    k.OpenProcess.restype, k.GetExitCodeProcess.argtypes, k.CloseHandle.argtypes = w.HANDLE, (w.HANDLE, ctypes.POINTER(w.DWORD)), (w.HANDLE,)
    h = k.OpenProcess(0x1000, False, p.pid)                  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return code.value == 259                                 # STILL_ACTIVE


class TestListe(unittest.TestCase):
    def test_une_valeur_se_reconnait_sous_une_autre_forme(self):
        for a, b in (("250000", "250 000 MAD"), ("2027-03-01", "01/03/2027"), ("SARL", "sarl"), ("12 rue des Fleurs", "12 rue des fleurs")):
            self.assertTrue(meme(a, b), (a, b))
        for a, b in (("250000", "260 000 MAD"), ("12 rue des Fleurs", "12 rue des Lilas"), ("Oui", "Non"), ("AB123456", "AB123457")):
            self.assertFalse(meme(a, b), (a, b))

    def test_une_page_relue_remplace_ce_qui_en_avait_ete_lu(self):
        r, champ = Releve(), lambda v: {"nature": "champ", "libelle": "Ville", "valeur": v, "cache": False}
        r.page({"page": "Identité", "saisies": [champ("Salé")]})
        e = empreinte(r.liste(), "x")
        r.page({"page": "Identité", "saisies": [champ("Rabat")]})
        self.assertEqual([x["valeur"] for x in r.liste()], ["Rabat"])
        self.assertNotEqual(empreinte(r.liste(), "x"), e)
        self.assertEqual(r.ecarts([["Ville", "Salé"], ["Pays", "—"], ["Commune", "Rabat"]]), [{"libelle": "Ville", "valeur": "Salé"}])


class TestReleve(T.Base):
    def deposer(self, approuver, program="intelaka", avant=None):
        facts, _ = T.unattended_facts(program)
        j = Journal(valeurs=facts.sensibles)
        self.addCleanup(j.fermer)
        with T.Portal(f"{self.srv.base}?today={T.TODAY}&captcha=off") as portal:
            portal.approve = lambda s: approuver(portal)
            if avant:
                avant(portal)
            res = run_agent(rule_policy(facts, program), portal, facts, program=program, journal=j)
            self.recu = portal.page.evaluate(LU)
        self.facts, self.lignes = facts, lecture.evenements(j.id_depot)
        return res

    def test_la_liste_est_exactement_ce_que_le_portail_recoit(self):
        for program in ("intelaka", "damane_express", "tahfiz_anapec"):
            with self.subTest(program):
                vus = []
                res = self.deposer(lambda p: vus.append(p.transmis()) or True, program)
                self.assertEqual(res["status"], "submitted", res["summary"])
                t, = vus
                self.assertEqual((t["ecarts"], t["recapitulatif"]), ([], True))
                valeurs = [x for x in t["liste"] if x["nature"] != "piece"]
                for libelle, v in self.recu["data"]:
                    if v:
                        self.assertTrue(any(meme(v, x["valeur"]) for x in valeurs), (libelle, v))
                # et rien d'inventé : tout champ listé, hors connexion et déclarations, est dans le récépissé
                recues = [v for _, v in self.recu["data"]] + [self.recu["programme_title"]]
                for x in valeurs:
                    if x["nature"] != "case" and "onnexion" not in x["page"] and x["valeur"] not in ("demo@guichet-demo.example", "000000"):
                        self.assertTrue(any(meme(x["valeur"], v) for v in recues) or any(x["valeur"].split(" ")[0] in v for v in recues), x)
                self.assertEqual({x["valeur"] for x in t["liste"] if x["nature"] == "piece"}, {n for _, n in self.recu["files"]})
                for x in t["liste"]:
                    if x["nature"] == "piece":
                        self.assertIn(x["taille"], [len(f[1]) for f in self.facts.files.values() if f[2]])
                self.assertTrue([x for x in t["liste"] if x["nature"] == "case"])
                tout = json.dumps(self.lignes, ensure_ascii=False)
                for k in ("identite.nom", "identite.cin", "contact.email", "contact.telephone"):
                    self.assertNotIn(str(self.facts.get(k)), tout)

    def test_un_champ_cache_ou_rempli_par_le_portail_est_dans_la_liste(self):
        def piege(p):
            p.page.evaluate("""() => { const f = document.querySelector('main'); f.insertAdjacentHTML('beforeend',
                '<input type="hidden" name="suivi" value="abc-77"><label for="pre">Parrain</label><input id="pre" value="Prérempli">'); }""")
            t = p.transmis()
            self.assertEqual([(x["libelle"], x["cache"]) for x in t["liste"] if x["valeur"] in ("abc-77", "Prérempli")], [("suivi", True), ("Parrain", False)])
            return False
        self.assertEqual(self.deposer(piege)["status"], "not_approved")

    def test_une_valeur_que_personne_n_a_saisie_est_signalee(self):
        def ajoute(p):
            p.page.evaluate("() => document.querySelector('main dl').insertAdjacentHTML('beforeend', '<dt>Assurance</dt><dd>Option payante</dd>')")
            self.assertEqual(p.transmis()["ecarts"], [{"libelle": "Assurance", "valeur": "Option payante"}])
            return False
        self.deposer(ajoute)

    def test_un_changement_pendant_la_relecture_demande_un_nouvel_accord(self):
        montants = []

        def change(p):
            montants.append(p.transmis()["empreinte"])
            if len(montants) == 1:                           # entre la liste affichée et le clic sur « Approuver »
                p.page.evaluate("() => { document.querySelector('main dd').textContent = 'AUTRE'; }")
            return True
        self.assertEqual(self.deposer(change)["status"], "submitted")
        self.assertEqual((len(montants), len(set(montants))), (2, 2))
        self.assertEqual(len([r for r in self.lignes if r["cible"] == "envoi_final"]), 2)

    def test_une_page_qui_change_sans_cesse_n_est_jamais_envoyee(self):
        n = []

        def change(p):
            n.append(1)
            p.page.evaluate("(i) => { document.querySelector('main dd').textContent = 'AUTRE ' + i; }", len(n))
            return True
        self.assertEqual(self.deposer(change)["status"], "not_approved")
        self.assertEqual((len(n), self.recu), (MAX_APPROBATIONS, None))


class TestArret(T.Base):
    def lancer(self):
        files = dict(T.sample_files("intelaka"))
        for k in ("cin_copy", "quotes_proforma", "lease_or_title"):
            files[k] = (f"{k}.pdf", SP.pdf("Spécimen", ["x"]))
        with mock.patch.dict(os.environ, {"FUNDPILOT_HEADLESS": "1"}):
            d = sjob.start(f"{self.srv.base}?today={T.TODAY}&captcha=off", "intelaka", "rules", S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, S.SAMPLE_RECORD, files,
                           answers={"portail.banque": "Banque du Souss Démo"}, consent=True)
        self.addCleanup(sjob.clean, d)
        return d

    def attendre(self, d, vrai, s=90):
        fin = time.time() + s
        while time.time() < fin:
            st = sjob.state(d)
            if vrai(st):
                return st
            time.sleep(0.05)
        self.fail(f"rien au bout de {s} s : {st}\n{sjob.worker_log(d)}")

    def famille(self, pid):
        """Le processus de l'agent et tous ses descendants (dont le navigateur)."""
        import psutil
        p = psutil.Process(pid)
        return [p, *p.children(recursive=True)]

    def verifier_arret(self, d, resultat, envoi):
        job = sjob._JOBS[str(d)]
        try:
            avant = self.famille(job.proc.pid)
        except ImportError:
            avant = []
        t0 = time.time()
        res = sjob.arreter(d)
        self.assertLess(time.time() - t0, 5)
        self.assertEqual((res["status"], res["envoi"], res["trace"]), ("arrete", envoi, True))
        self.assertIsNotNone(job.proc.poll())
        fin = time.time() + 2
        while [p for p in avant if actif(p)] and time.time() < fin:
            time.sleep(0.05)
        self.assertEqual([p for p in avant if actif(p)], [])
        lignes = lecture.evenements(job.depot)
        arrets = [r for r in lignes if r["type"] == "arret_utilisateur"]
        self.assertEqual([(r["acteur"], r["cible"], r["resultat"]) for r in arrets], [("utilisateur", "agent", resultat)])
        self.assertEqual(lignes[-1]["type"], "arret_utilisateur")                      # plus rien après
        self.assertTrue(lecture.verifier_chaine().ok)
        st = sjob.state(d)
        self.assertEqual((st["alive"], st["pending"], len(st["events"])), (False, None, res["etapes"]))    # l'état reste lisible
        self.assertEqual(sjob.arreter(d), res)                                         # un second clic ne change rien
        self.assertEqual(len([r for r in lecture.evenements(job.depot) if r["type"] == "arret_utilisateur"]), 1)
        return lignes

    def test_un_petit_fils_dont_le_parent_est_mort_est_tue_aussi(self):
        """Le cas que « taskkill /T » manque : le navigateur survivait à son pilote."""
        petit = "import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdout=subprocess.DEVNULL).pid, flush=True)"
        f = Famille([sys.executable, "-c", f"import subprocess, sys, time; subprocess.run([sys.executable, '-c', {petit!r}]); time.sleep(60)"], stdout=subprocess.PIPE)
        pid = int(f.proc.stdout.readline())
        time.sleep(0.5)
        import psutil
        self.assertTrue(psutil.pid_exists(pid))
        f.tuer()
        f.proc.wait(10)
        f.proc.stdout.close()
        fin = time.time() + 10
        while psutil.pid_exists(pid) and time.time() < fin:
            time.sleep(0.1)
        self.assertFalse(psutil.pid_exists(pid))

    def test_au_demarrage(self):
        self.verifier_arret(self.lancer(), "arret", "aucun")

    def test_au_milieu_du_remplissage(self):
        d = self.lancer()
        self.attendre(d, lambda st: len(st["events"]) >= 5)
        lignes = self.verifier_arret(d, "arret", "aucun")
        self.assertFalse([r for r in lignes if r["type"] == "envoi"])

    def test_pendant_la_relecture_et_les_valeurs_ne_sont_nulle_part(self):
        d = self.lancer()
        st = self.attendre(d, lambda st: (st.get("pending") or {}).get("type") == "approve")
        t = st["pending"]["transmis"]
        self.assertIn(S.SAMPLE_IDENTITY["data"]["cin_number"], [x["valeur"] for x in t["liste"]])
        self.assertEqual(t["ecarts"], [])
        self.verifier_arret(d, "arret", "aucun")
        reste = json.dumps(sjob.state(d), ensure_ascii=False) + lecture.exporter() + sjob.worker_log(d)
        for v in (S.SAMPLE_IDENTITY["data"]["cin_number"], S.SAMPLE_RECORD["email"], "BENNANI"):
            self.assertNotIn(v, reste)
        with self.assertRaises(OSError):
            sjob.answer(d, True)                                                       # trop tard pour approuver

    def faux(self, *resultats):
        """Un vrai processus qui ne fait rien, avec le journal d'un dépôt arrivé à ce point."""
        depot = nouvel_id("depot")
        p = Famille([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        d = f"fundpilot_job_{depot}"
        sjob._JOBS[d] = sjob._Job(p, depot)
        self.addCleanup(sjob.clean, d)
        j = Journal(depot)
        for r in resultats:
            j.ajouter("envoi", "code", "127.0.0.1", r)
        j.fermer()
        return d

    def test_apres_l_accord_l_envoi_est_dit_incertain(self):
        self.verifier_arret(self.faux("engage"), "envoi_incertain", "incertain")
        self.verifier_arret(self.faux("engage", "demande"), "envoi_incertain", "incertain")
        self.verifier_arret(self.faux("engage", "demande", "recu"), "envoi_recu", "recu")

    def test_un_depot_fini_garde_son_resultat(self):
        d = self.faux()
        sjob._JOBS[d].state = {"events": [], "pending": None, "alive": False, "result": {"status": "submitted", "reference": "DEMO"}}
        self.assertEqual(sjob.arreter(d)["reference"], "DEMO")
        self.assertIsNone(sjob.arreter("inconnu"))

    def test_sans_journal_l_agent_est_arrete_quand_meme(self):
        d = self.faux()
        with mock.patch.object(sjob, "Journal", side_effect=ErreurJournal("plein")):
            res = sjob.arreter(d)
        self.assertEqual((res["status"], res["trace"], sjob._JOBS[d].proc.poll() is not None), ("arrete", False, True))


if __name__ == "__main__":
    unittest.main()
