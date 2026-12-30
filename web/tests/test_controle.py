"""Le contrôle humain dans un vrai navigateur, avec le vrai agent et le portail local : relecture, « Arrêter », et champs de la carte non lus.
Même montage que api/test_e2e.py. Avant :  cd web ; npm run build:e2e
Lancer, depuis la racine :  python -m web.tests.parcours web.tests.test_controle"""
import copy
import json
import re
import unittest
from unittest import mock

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from audit import lecture
from dossier import sample
from services import identity
from services import test_services as T
from web.tests import mesures


@unittest.skipUnless((E.ROOT / "web" / "dist-e2e" / "index.html").exists(), "interface non construite (cd web ; npm run build:e2e)")
class TestControle(unittest.TestCase):
    setUp, shot, click, to_the_dossier, fill_the_fiche, built, clean = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click", "to_the_dossier", "fill_the_fiche", "built", "clean"))

    def a_l_envoi(self):
        p = self.page
        self.to_the_dossier(status=False)
        self.fill_the_fiche()
        must = p.locator(".pieces .card").filter(has=p.get_by_text(re.compile("^obligatoire"))).filter(has=p.locator("input[type=file]"))
        for left in range(must.count(), 0, -1):
            must.first.locator("input[type=file]").set_input_files({"name": "piece.pdf", "mimeType": "application/pdf", "buffer": T.PDF})
            expect(must).to_have_count(left - 1)
        p.get_by_label(re.compile("^Choisir un fichier : .*CIN")).set_input_files({"name": "cin.pdf", "mimeType": "application/pdf", "buffer": T.PDF})
        self.click("Construire le dossier")
        self.built()
        self.click("Continuer : envoi")
        p.get_by_label("Adresse du portail").fill(self.portal)
        p.get_by_label("Quelle banque partenaire choisissez-vous ?").select_option("Caisse du Rif Démo")
        effectif = p.get_by_label(re.compile("^Nombre de salariés"))
        if effectif.count():
            effectif.fill("0")
        p.get_by_label("Quel est le statut juridique de l'entreprise ?").select_option("Société en cours de création")
        p.get_by_label(re.compile("^J’autorise l’agent")).check()

    def test_relire_arreter_et_reprendre(self):
        p, cin = self.page, sample.SAMPLE_IDENTITY["data"]["cin_number"]
        deja = len(lecture.evenements(type="arret_utilisateur"))
        arreter = p.get_by_role("button", name=re.compile("^Arrêter l’agent"))
        self.a_l_envoi()
        expect(arreter).to_have_count(0)

        # 1. l'agent travaille : le bouton suit la personne sur tous les écrans, sans qu'il faille défiler
        self.click("Lancer l’agent")
        expect(arreter).to_be_in_viewport()
        self.assertEqual(arreter.inner_text(), "Arrêter")
        for lien in ("Suivi", "Comment ça marche", "Dossier et envoi"):
            p.get_by_role("link", name=lien).first.click()
            expect(arreter).to_be_in_viewport()
        arreter.click()
        expect(arreter).to_have_count(0)
        p.get_by_role("button", name="Continuer : envoi").click()
        expect(p.get_by_text("Agent arrêté à votre demande. Rien n'a été soumis au portail.")).to_be_visible()
        expect(p.get_by_role("button", name="Approuver et soumettre")).to_have_count(0)
        self.shot("c1-arrete")

        # 2. l'état est gardé : on relance sans rien ressaisir, jusqu'à la relecture
        self.click("Fermer cette exécution")
        expect(p.get_by_label("Quelle banque partenaire choisissez-vous ?")).to_have_value("Caisse du Rif Démo")
        self.click("Lancer l’agent")
        liste = p.get_by_role("region", name="Ce qui sera transmis")
        expect(liste).to_be_visible(timeout=90000)
        expect(arreter).to_be_in_viewport()
        self.assertNotIn(cin, p.content())                     # masquées tant que la personne ne les demande pas : pas même dans la page
        pieces = liste.locator("tr[data-nature=piece]")
        expect(pieces.filter(has_text=re.compile(r"P\d\d_\S*CIN\S*\.pdf", re.I))).to_have_count(1)
        self.assertGreater(pieces.count(), 3)
        liste.get_by_label(re.compile("^Afficher les valeurs")).check()
        expect(liste.get_by_text(cin, exact=True)).to_be_visible()
        expect(liste.get_by_text("Caisse du Rif Démo", exact=True)).to_be_visible()
        for width in (1280, 390):
            p.set_viewport_size({"width": width, "height": 850})
            self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual(p.evaluate(mesures.COUPES, ".review, .stopbar"), [])      # ni mot coupé, ni nom de fichier tronqué
            self.assertEqual(p.evaluate(mesures.MONTANTS, ".review table"), [])
            self.shot(f"c2-relecture-{width}")
        for i in range(liste.locator("tbody tr").count()):     # à 390 px : le libellé, puis la valeur dessous, sur toute la largeur
            libelle, valeur = (liste.locator("tbody tr").nth(i).locator(x).bounding_box() for x in ("th", "td:last-child"))
            self.assertGreaterEqual(valeur["y"], libelle["y"] + libelle["height"] - 1)
            self.assertAlmostEqual(valeur["width"], libelle["width"], delta=1)
        expect(p.get_by_role("complementary", name="Agent de dépôt en cours")).to_contain_text("rien n’est encore envoyé")
        m = p.evaluate(mesures.BARRE)
        self.assertLessEqual(m["pied"], m["haut"] + 1, m)
        expect(liste.get_by_role("row").nth(1)).to_be_attached()                       # empilé, le tableau en reste un pour un lecteur d'écran
        p.set_viewport_size({"width": 1280, "height": 900})
        lignes = [r.inner_text() for r in liste.locator("tbody tr").all()]

        # 3. arrêt pendant la relecture : rien n'est parti
        arreter.click()
        expect(p.get_by_text("Agent arrêté à votre demande. Rien n'a été soumis au portail.")).to_be_visible()
        expect(liste).to_have_count(0)
        self.click("Fermer cette exécution")
        expect(p.get_by_text(re.compile("Référence du récépissé"))).to_have_count(0)

        # 4. la même liste revient, et cette fois elle part
        self.click("Lancer l’agent")
        expect(liste).to_be_visible(timeout=90000)
        liste.get_by_label(re.compile("^Afficher les valeurs")).check()
        self.assertEqual([r.inner_text() for r in liste.locator("tbody tr").all()], lignes)
        self.click("Approuver et soumettre")
        expect(p.get_by_text("(vérifiée par rapport à vos données)")).to_be_visible(timeout=60000)
        expect(arreter).to_have_count(0)

        arrets = lecture.evenements(type="arret_utilisateur")[deja:]
        self.assertEqual([(r["acteur"], r["resultat"]) for r in arrets], [("utilisateur", "arret")] * 2)
        self.assertNotIn(cin, json.dumps(lecture.evenements(), ensure_ascii=False))
        self.assertTrue(lecture.verifier_chaine().ok)
        self.clean()

    def test_un_champ_de_la_carte_non_lu_se_saisit_a_la_main_et_se_confirme(self):
        p = self.page
        lu = copy.deepcopy(identity.read_card.return_value)
        lu[2]["front"]["fields"].pop("last_name")
        with mock.patch.object(identity, "read_card", return_value=lu):
            p.goto("/identite")
            accord = p.get_by_label(re.compile("^J'accepte que FundPilot"))
            accord.click()
            expect(accord).to_be_checked()
            p.get_by_role("tab", name="Téléverser des photos").click()
            for face in ("Recto", "Verso"):
                p.get_by_label(re.compile(face)).set_input_files({"name": face + ".jpg", "mimeType": "image/jpeg", "buffer": self.jpg})
            self.click("Lire la carte")
        nom = p.get_by_label("Nom (non lu)", exact=True)
        expect(nom).to_have_value("")
        expect(p.get_by_role("button", name="Reprendre la photo").first).to_be_visible()
        nom.fill("BENNANI")
        compare = p.get_by_label("J’ai comparé à ma carte les champs que j’ai saisis à la main.")
        expect(compare).not_to_be_checked()
        self.shot("c3-saisie-a-la-main")
        compare.check()
        self.click("Confirmer les données")
        expect(p.get_by_label(re.compile(": selfie"))).to_be_attached()
        self.assertEqual((self.problems, self.outside), ([], []))


if __name__ == "__main__":
    unittest.main()
