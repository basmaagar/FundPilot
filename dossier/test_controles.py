"""Contrôles du texte généré : motifs personnels, nombres, promesses ; repli sur le texte déterministe et trace dans le journal, sans la valeur.
Lancer :  python -m unittest dossier.test_controles"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dossier import test_env  # noqa: F401
from dossier import agent as A, controles as C, cv, prose, sample as S, templates as T
from audit import lecture
from kb import eligibility as elig

KB = {p["id"]: p for p in elig.load_kb()["programs"]}


def contexte(rec=None, prog="intelaka"):
    rec = dict(rec or S.SAMPLE_RECORD)
    return T.make_context(rec, KB[prog], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, formal_texts=A.formalmod.make_formal(rec)[0])


class TestPersonnel(unittest.TestCase):
    def setUp(self):
        self.ctx = contexte()

    def refus(self, t):
        return C.personnels(t, [self.ctx["record"], self.ctx["identity"]])

    def test_ce_qui_n_est_pas_dans_le_dossier_est_refuse(self):
        for t in ("titulaire de la CIN BK987654", "CIN bk987654.", "CIN J 98765", "carte BK-987654"):
            self.assertEqual(self.refus(t), [C.CIN], t)
        for t in ("joignable au 06 12 34 56 78", "tél. +212 6 12 34 56 78", "0612345678", "00212 612-345-678", "05.22.12.34.56"):
            self.assertEqual(self.refus(t), [C.TELEPHONE], t)
        for t in ("écrivez à contact@exemple.ma", "contact (at) exemple.ma", "a.b+c@mail.exemple.com"):
            self.assertEqual(self.refus(t), [C.EMAIL], t)

    def test_les_donnees_de_la_personne_et_les_montants_passent(self):
        d = S.SAMPLE_IDENTITY["data"]
        for t in (f"CIN {d['cin_number']}", "au 06 00 00 00 00", "au +212 6 00 00 00 00", "youssef.test@example.com", "un crédit de 250 000 MAD", "à 1 200 000 MAD", "en 2027", "a 250000 MAD"):
            self.assertEqual(self.refus(t), [], t)


class TestPromesse(unittest.TestCase):
    def test_refusees(self):
        for t in ("Le financement est garanti.", "Vous obtiendrez le crédit.", "vous l'obtiendrez : financement garanti à 100 %", "Le prêt sera accordé rapidement.", "La demande sera acceptée par la banque.",
                  "Le porteur obtiendra un crédit.", "L'obtention est assurée.", "un succès assuré", "Le projet garantit la réussite.", "Vous êtes certain d'obtenir l'aide.", "La réussite est garantie.",
                  "Votre dossier sera approuvé.", "sans aucun risque", "Funding is guaranteed.", "L’accord est certain."):
            self.assertTrue(C.promesse(t), t)

    def test_les_faits_sur_la_garantie_passent(self):
        for t in ("La garantie de Tamwilcom couvre une partie du crédit.", "un crédit garanti par Tamwilcom", "crédit garanti dans le cadre du programme", "une demande de garantie", "Le projet sollicite un crédit.",
                  "Le porteur espère obtenir un financement.", "Les fonds serviront à acheter des machines.", "La garantie est accordée par la banque selon le dossier.", "fonds de garantie"):
            self.assertFalse(C.promesse(t), t)


class TestNombres(unittest.TestCase):
    def setUp(self):
        self.ctx = contexte()

    def mauvais(self, t):
        return C.nombres_inventes(t, self.ctx)

    def test_les_nombres_du_dossier_et_du_calcul_passent(self):
        r = self.ctx["forecast"]["rows"][1]
        for t in ("Un crédit de 250 000 MAD sur 60 mois au taux de 4,5 %.", "crédit de 250.000 DH", "un crédit de 0,25 million de dirhams", "deux cent cinquante mille dirhams", "sur cinq ans", "un crédit sur 5 ans",
                  f"Le chiffre d'affaires de l'année 2 atteint {A.fmt(r['revenue'])} MAD", "environ 0,81 MDH en année 2", "l'apport représente 28,6 % des besoins", "soit 29 % des besoins", "trois emplois", "3 emplois", "15 boutiques et 6 hôtels",
                  "80 m2", "mars 2027", "deux salons par an", "sur 12 mois", "une équipe", "savons à 35 DH"):
            self.assertEqual(self.mauvais(t), 0, (t, C.nombres(t)))

    def test_les_nombres_inventes_sont_vus_meme_en_lettres_ou_de_la_mauvaise_nature(self):
        for t in ("250 clients", "un marché de 40 millions de dirhams", "une croissance de 35 %", "sept emplois", "7 emplois", "une vingtaine de clients", "quatre-vingt-dix clients", "crédit de 260 000 MAD", "250 000 clients par 4 villes",
                  "un crédit sur 7 ans", "année 6", "un taux de 60 %", "trois cent mille dirhams", "un crédit de 2,5 millions de dirhams", "60 MAD"):
            self.assertGreater(self.mauvais(t), 0, (t, C.nombres(t)))

    def test_lecture_des_nombres_en_lettres(self):
        for t, v in (("quatre-vingt-dix-sept clients", 97), ("deux cent cinquante mille", 250000), ("soixante et onze", 71), ("un million deux cent mille", 1200000), ("quatre-vingts", 80), ("mille", 1000), ("une centaine", 100)):
            self.assertEqual(C.nombres(t)[-1][0], v, t)
        self.assertEqual(C.nombres("un atelier et une boutique"), [])

    def test_aucun_texte_deterministe_n_est_refuse(self):
        """Sinon le repli lui-même ne passerait pas ses propres contrôles."""
        for pid in KB:
            ctx = contexte(prog=pid)
            for s in prose.SECTIONS:
                t = prose.fallback(s, ctx["record"], ctx)
                self.assertEqual(C.controler(t, ctx), [], (pid, s, C.nombres(t)))


class Modele:
    """Un modèle qui ajoute `ajout` à chaque texte, par ailleurs correct."""
    available = True

    def __init__(self, ctx, ajout, formel=""):
        self.ctx, self.ajout, self.formel = ctx, ajout, formel

    def section(self, s):
        return prose.fallback(s, self.ctx["record"], self.ctx) + " " + self.ajout

    def extract_many(self, prompt, system=""):
        return {k: self.section(k) for k in json.loads(prompt.split("SECTIONS: ", 1)[1])} if "SECTIONS: " in prompt else None

    def write(self, prompt, system=""):
        return next(self.section(s) for s, d in prose.SECTIONS.items() if d["title"] in prompt)

    def extract(self, prompt, system=""):
        if not self.formel:
            return {}
        return {"need_problem": "Les hôtels et les boutiques du terroir manquent de fournisseurs locaux réguliers de cosmétiques naturels de qualité constante" + self.formel}


class TestConstruction(unittest.TestCase):
    def setUp(self):
        A._CACHE.clear()
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"FUNDPILOT_AUDIT_DB": self.tmp.name + "/j.sqlite"})
        p.start()
        self.addCleanup(p.stop)
        self.ctx = contexte()

    def construire(self, llm, rec=None):
        out = A.build_all(A.Dossier(["business_plan"], dict(rec or S.SAMPLE_RECORD)), KB["intelaka"], S.SAMPLE_IDENTITY, S.SAMPLE_PROFILE, llm)
        return out, A.read_upload("x.docx", out["files"]["Business_plan.docx"])

    def test_un_texte_refuse_devient_le_texte_deterministe_et_le_refus_est_note_sans_la_valeur(self):
        temoin = self.construire(None)[1]
        for ajout, motif, trace in (("Son responsable, titulaire de la CIN BK987654, suit le projet.", C.CIN, "987654"), ("Il est joignable au 06 12 34 56 78.", C.TELEPHONE, "12 34"),
                                    ("Le financement est garanti.", C.PROMESSE, "est garanti"), ("Le projet vise sept villes du pays.", C.NOMBRE, "sept villes"), ("Le projet vise 87 villes.", C.NOMBRE, "87 villes")):
            with self.subTest(motif):
                A._CACHE.clear()
                avant = len(lecture.evenements(type="texte_refuse"))
                out, texte = self.construire(Modele(self.ctx, ajout))
                self.assertNotIn(trace, texte)
                self.assertEqual(texte, temoin)
                lignes = lecture.evenements(type="texte_refuse")[avant:]
                self.assertEqual({r["cible"] for r in lignes}, set(A.DOC_SECTIONS["business_plan"]))
                self.assertTrue(all(motif in r["detail"]["motifs"] and r["resultat"] == "texte_deterministe" for r in lignes))
                self.assertNotIn(trace, lecture.exporter())
                self.assertNotIn(trace, json.dumps(out["report"], ensure_ascii=False))
                self.assertTrue(any("refusés par les contrôles" in t for _, t in out["report"]["findings"]))
        self.assertTrue(lecture.verifier_chaine().ok)

    def test_un_bon_texte_reste_et_rien_n_est_journalise(self):
        out, texte = self.construire(Modele(self.ctx, "Le porteur de projet suit chaque étape avec soin."))
        self.assertIn("suit chaque étape avec soin", texte)
        self.assertEqual((out["report"]["refus"], os.path.exists(os.environ["FUNDPILOT_AUDIT_DB"])), ([], False))

    def test_une_phrase_reformulee_passe_le_meme_controle(self):
        bon, mauvais = " à ce jour.", " ; le succès est assuré pour ce projet."
        self.assertEqual(self.construire(Modele(self.ctx, "", bon))[0]["report"]["formal_origin"]["need_problem"], "model")
        out, texte = self.construire(Modele(self.ctx, "", mauvais))
        self.assertNotIn("succès est assuré", texte)
        self.assertEqual(out["report"]["formal_origin"]["need_problem"], "rules")
        self.assertIn({"texte": "need_problem", "motifs": [C.PROMESSE]}, out["report"]["refus"])

    def test_un_texte_garde_en_memoire_est_recontrole(self):
        A._CACHE[A._cache_key("marche", self.ctx)] = "Le financement est garanti."
        texte, origine = A.draft_many(["marche"], self.ctx, Modele(self.ctx, ""))["marche"]
        self.assertNotIn("garanti", texte)
        with mock.patch.object(A, "draft_many", return_value={s: ("Le financement est garanti.", "model") for s in A.DOC_SECTIONS["business_plan"]}):
            self.assertNotIn("est garanti", self.construire(Modele(self.ctx, ""))[1])       # le dernier contrôle ne fait confiance à personne

    def test_les_mots_de_la_personne_ne_sont_pas_reecrits_mais_signales(self):
        out, texte = self.construire(None, dict(S.SAMPLE_RECORD, competitive_advantage="un financement garanti et des clients fidèles"))
        self.assertIn("financement garanti", texte)
        self.assertTrue(any("promesse" in t and "vantage" in t for _, t in out["report"]["findings"]))

    def test_sans_journal_le_texte_est_quand_meme_remplace(self):
        with mock.patch.dict(os.environ, {"FUNDPILOT_AUDIT_DB": self.tmp.name}), self.assertLogs("fundpilot.dossier", "ERROR"):     # un dossier n'est pas une base
            out, texte = self.construire(Modele(self.ctx, "Le financement est garanti."))
        self.assertNotIn("est garanti", texte)
        self.assertTrue(any("journal d'audit" in t for _, t in out["report"]["findings"]))

    def test_les_propositions_du_modele_aussi(self):
        class M:
            available = True

            def __init__(self, t):
                self.t = t

            def extract(self, prompt, system=""):
                return {"profile": self.t, "risks": self.t}
        long = "Responsable de production dans une coopérative, il encadre une équipe, suit la qualité des produits et connaît bien les attentes des clients professionnels du secteur."
        fiche = {"project_summary": "Atelier de savons à Salé", "city": "Salé"}
        faits = cv.normalize({"experiences": [{"title": "Responsable", "missions": []}]})
        self.assertEqual(cv.propose_profile({}, faits, M(long))[1], "model")
        self.assertIn("risks", A.suggest_texts(fiche, ["risks"], M(long)))
        for ajout in (" Le crédit sera accordé.", " CIN BK987654."):
            self.assertEqual(cv.propose_profile({}, faits, M(long + ajout))[1], "template")
            self.assertEqual(A.suggest_texts(fiche, ["risks"], M(long + ajout)), {})


class TestMigration(unittest.TestCase):
    def test_un_journal_de_la_version_1_garde_ses_lignes_ses_empreintes_et_sa_numerotation(self):
        from audit import Journal, base, maintenance, nouvel_id
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db = Path(d) / "j.sqlite"
            with mock.patch.object(base, "migrations", lambda m=base.migrations(): m[:1]):
                garde, efface = Journal(nouvel_id("depot"), chemin=db), Journal(nouvel_id("depot"), chemin=db)
                for i in range(4):
                    garde.ajouter("action_agent", "code", f"Champ {i}", "ok", i=i)
                    efface.ajouter("action_agent", "code", "x", "ok")
                with self.assertRaises(base.ErreurJournal):
                    garde.ajouter("texte_refuse", "code")
                maintenance.supprimer_depot(efface.id_depot, demande_utilisateur=True, chemin=db)
                avant = lecture.evenements(chemin=db)
                garde.fermer()
                efface.fermer()
            j = Journal(garde.id_depot, chemin=db)
            self.assertEqual(lecture.evenements(chemin=db), avant)
            self.assertEqual(j.ajouter("texte_refuse", "code", "resume", "texte_deterministe"), 9)       # le dernier numéro effacé n'est jamais redonné
            self.assertEqual(j.ajouter("arret_utilisateur", "utilisateur", "agent", "arret"), 10)
            self.assertEqual(lecture.verifier_chaine(db)[:2], (True, 6))
            j.fermer()


if __name__ == "__main__":
    unittest.main()
