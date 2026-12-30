"""La revue du dossier dans un vrai navigateur : l'échange en direct, l'arrêt, puis garder, accepter ou modifier ; et ce qui se voit à 1280 et 390 px.
Le modèle est absent (mode automatique) ou faux. Avant :  cd web ; npm run build:e2e
Lancer, depuis la racine :  python -m web.tests.parcours web.tests.test_revue"""
import json
import re
import threading
import unittest
from unittest import mock

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from api import app as web
from dossier import agent as dag
from services import dossier as dservice
from services import revue as service
from web.tests import mesures

CIBLES = """() => [...document.querySelectorAll('.revue button, .revue summary, .revue textarea')].filter((e) => e.checkVisibility()).filter((e) => {
  const r = e.getBoundingClientRect(); return r.height < 44 || r.width < 44 }).map((e) => e.textContent.trim())"""
DEBORDE = """() => [...document.querySelectorAll('.revue *')].filter((e) => e.checkVisibility() && !e.closest('.sr')).filter((e) => {
  const r = e.getBoundingClientRect(); return r.right > document.documentElement.clientWidth + 1 || r.left < -1 }).map((e) => e.className || e.tagName)"""


@unittest.skipUnless((E.ROOT / "web" / "dist-e2e" / "index.html").exists(), "interface non construite (cd web ; npm run build:e2e)")
class TestRevue(unittest.TestCase):
    setUp, shot, click, to_the_dossier, fill_the_fiche, built, clean = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click", "to_the_dossier", "fill_the_fiche", "built", "clean"))

    def construit(self):
        self.to_the_dossier()
        self.fill_the_fiche()
        self.click("Construire le dossier")
        self.built()
        self.panneau = self.page.get_by_role("region", name="Trois agents relisent vos documents.")
        expect(self.panneau).to_be_visible()
        self.ss = next(iter(web.store._all.values())).ss

    def fichiers(self):
        return dict(self.ss["dossier_out"]["intelaka"]["files"])

    def lisible(self, nom):
        """Rien ne déborde, rien n'est coupé, 4,5:1 partout, cibles de 44 px ; aux deux largeurs."""
        p = self.page
        for largeur in (1280, 390):
            p.set_viewport_size({"width": largeur, "height": 850})
            p.wait_for_timeout(350)
            self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), largeur, nom)
            self.assertEqual(p.evaluate(DEBORDE), [], (nom, largeur))
            self.assertEqual(p.evaluate(CIBLES), [], (nom, largeur))
            self.assertEqual(p.evaluate(mesures.CONTRASTES, ".revue"), [], (nom, largeur))
            self.assertEqual(p.evaluate(mesures.COUPES, ".revue"), [], (nom, largeur))
            self.shot(f"{nom}_{largeur}")
        p.set_viewport_size({"width": 1280, "height": 900})

    def test_un_parcours_complet_en_mode_automatique(self):
        p = self.page
        self.construit()
        avant, fil = self.fichiers(), self.panneau.get_by_role("list", name="Échange des agents").locator("> li")
        expect(self.panneau.get_by_text("Mode sans modèle", exact=True)).to_be_visible()
        expect(self.panneau.get_by_role("button", name=re.compile("mode modèle"))).to_be_disabled()      # pas de clé
        self.lisible("47_revue_avant")

        # 1. l'échange se lit message par message ; « Arrêter » reste là et laisse tout intact
        self.click("Faire relire par le banquier")
        expect(fil).to_have_count(1)
        arreter = self.panneau.get_by_role("button", name="Arrêter", exact=True)
        expect(arreter).to_be_enabled()
        arreter.click()
        expect(self.panneau.get_by_text("Vos documents d’origine sont conservés, rien n’a été modifié.")).to_be_visible()
        expect(self.panneau.get_by_role("button", name="Accepter les versions révisées")).to_have_count(0)
        self.assertEqual(self.fichiers(), avant)

        # 2. une revue entière : les trois rôles, leurs outils, les sources, l'avant et l'après, les contrôles, les notes
        self.click("Relancer la revue")
        accepter = self.panneau.get_by_role("button", name="Accepter les versions révisées")
        expect(accepter).to_be_visible(timeout=20000)
        for role in ("redacteur", "banquier", "verificateur", "resultat"):
            self.assertGreaterEqual(fil.and_(p.locator("." + role)).count(), 1, role)
        for texte in ("lire_calculs", "liste_de_controle", "comparer_nombres"):
            expect(fil.get_by_text(texte, exact=True).first).to_be_visible()
        expect(fil.get_by_text(re.compile("^Source : ")).first).to_be_visible()
        expect(fil.get_by_text(re.compile(r"^\d+/10 → \d+/10$"))).to_have_count(3)
        self.assertGreater(fil.locator(".diff").count(), 0)
        expect(self.panneau.get_by_text(re.compile("Appels au modèle : 0"))).to_be_visible()
        self.assertEqual(self.fichiers(), avant)

        # 3. un rechargement retrouve la revue, d'un coup ; puis la personne accepte
        p.reload()
        expect(accepter).to_be_visible()
        self.lisible("49_revue_resultat")
        accepter.click()
        expect(self.panneau.get_by_text(re.compile("^Les documents ont été refaits"))).to_be_visible()
        self.assertIn("12. Pièces à joindre", dag._docx_text(self.fichiers()["Business_plan.docx"]))
        self.lisible("50_revue_acceptee")
        garder = self.panneau.get_by_role("button", name="Garder pour réutiliser : Description du projet")
        garder.click()
        expect(self.panneau.get_by_text("« Description du projet » est gardé dans vos textes réutilisables.")).to_be_visible()
        self.clean()

    def test_modifier_a_la_main_et_mouvement_reduit(self):
        p = self.page
        self.construit()
        p.emulate_media(reduced_motion="reduce")
        self.click("Faire relire par le banquier")
        self.click("Modifier à la main")
        self.assertEqual(p.evaluate("document.querySelector('.message').getAnimations().length"), 0)
        self.lisible("51_revue_modifier")
        p.get_by_label("Business plan : Marché, clients et concurrence").fill("Nos 45 clients réguliers achètent déjà au marché du quartier.")
        self.click("Enregistrer mes textes")
        expect(self.panneau.get_by_text(re.compile("Le nombre « 45 » ne vient ni des calculs"))).to_be_visible()
        self.assertIn("Nos 45 clients", dag._docx_text(self.fichiers()["Business_plan.docx"]))
        self.clean()

    def test_avec_un_faux_modele_le_direct_la_bascule_et_l_arret(self):
        lacher = threading.Event()
        self.addCleanup(lacher.set)

        def modele(demande, systeme, delai):
            if "chargé de crédit" in systeme:
                return json.dumps({"actions": [{"outil": "signaler", "document": "business_plan", "section": "marche", "severite": "a_revoir", "texte": "Décrivez mieux vos clients et vos concurrents."}]})
            lacher.wait(20)
            return "{}"
        for q in (mock.patch.object(web, "api_key", return_value="cle-fausse"), mock.patch.object(dservice, "api_key", return_value="cle-fausse"),
                  mock.patch.object(service, "modele_de", return_value=modele)):
            q.start()
            self.addCleanup(q.stop)
        self.construit()
        avant = self.fichiers()
        bascule = self.panneau.get_by_role("button", name="Démonstration : passer sans modèle")
        bascule.click()
        expect(self.panneau.get_by_text("Mode sans modèle", exact=True)).to_be_visible()
        self.panneau.get_by_role("button", name="Revenir au mode modèle").click()
        self.click("Faire relire par le banquier")
        expect(self.panneau.get_by_text("Mode modèle", exact=True)).to_be_visible()
        expect(self.panneau.get_by_text("Avis non sourcé")).to_be_visible()
        expect(self.panneau.get_by_text("Conseil", exact=True)).to_be_visible()       # « à revoir » sans source : plafonné
        expect(self.panneau.get_by_text("Les agents travaillent…")).to_be_visible()
        self.lisible("48_revue_en_cours")
        self.panneau.get_by_role("button", name="Arrêter", exact=True).click()
        expect(self.panneau.get_by_text("Revue arrêtée.")).to_be_visible()
        self.assertEqual(self.fichiers(), avant)
        self.clean()


if __name__ == "__main__":
    unittest.main()
