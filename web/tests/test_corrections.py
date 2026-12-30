"""Ce que l'audit de l'interface a fait corriger, mesuré dans un vrai navigateur à 390 et 1280 px. Aucun agent ne tourne ici.
Avant :  cd web ; npm run build:e2e        Lancer, depuis la racine :  python -m web.tests.parcours web.tests.test_corrections"""
import re
import unittest
from unittest import mock

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from services import portal
from services.texts import PROGS, pname
from web.tests import mesures, test_pistes                 # le module, pas la classe : ses tests ne doivent pas tourner deux fois


@unittest.skipUnless((E.ROOT / "web" / "dist-e2e" / "index.html").exists(), "interface non construite (cd web ; npm run build:e2e)")
class TestCorrections(unittest.TestCase):
    setUp, shot, click, to_the_dossier = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click", "to_the_dossier"))
    to_the_priority, to_the_routes, fits = (getattr(test_pistes.TestPistes, n) for n in ("to_the_priority", "to_the_routes", "fits"))

    def test_la_barre_arreter_ne_recouvre_jamais_le_pied_de_page(self):
        p = self.page
        un, deux = {"id": "intelaka", "name": pname("intelaka"), "relecture": False}, {"id": "charte_tpme", "name": pname("charte_tpme"), "relecture": True}
        for runs in ([un], [un, deux]):
            with mock.patch.object(portal, "actifs", return_value=runs):
                p.goto("/suivi")
                barre = p.get_by_role("complementary", name="Agent de dépôt en cours")
                expect(barre.get_by_role("button")).to_have_count(len(runs))
                for width in (1280, 390, 320):
                    p.set_viewport_size({"width": width, "height": 844})
                    p.wait_for_function("() => Math.abs(parseFloat(getComputedStyle(document.body).paddingBottom) - document.querySelector('.stopbar').offsetHeight) <= 1")
                    m = p.evaluate(mesures.BARRE)
                    self.assertGreater(m["barre"], 40)
                    self.assertLessEqual(m["pied"], m["haut"] + 1, (len(runs), width, m))
                    self.assertLess(m["barre"], 844 / 3, (len(runs), width, m))
                    self.assertEqual(p.evaluate(mesures.COUPES, ".stopbar"), [])
                    self.assertEqual(p.evaluate(mesures.CONTRASTES, ".stopbar"), [])
                    self.shot(f"arreter-{len(runs)}-{width}")
                textes = barre.locator("span").all_inner_texts()
                self.assertNotIn("rien n’est encore envoyé", textes[0])
                if len(runs) == 2:
                    self.assertIn("rien n’est encore envoyé", textes[1])
        p.wait_for_function("() => !document.querySelector('.stopbar') && parseFloat(getComputedStyle(document.body).paddingBottom) === 0")      # plus d'agent : la place est rendue

    def test_les_exemples_dans_les_champs_se_lisent(self):
        p = self.page
        p.goto("/objectif")
        p.get_by_role("button", name=re.compile("équip", re.I)).first.click()
        p.get_by_role("button", name="Société (SARL)").click()
        expect(p.get_by_label(re.compile("^Coût total"))).to_be_visible()
        vus = p.evaluate(mesures.EXEMPLES)
        p.goto("/envoi")
        p.locator("details > summary").first.wait_for()
        for resume in p.locator("details > summary").all():
            resume.click()
        p.get_by_label("Votre question").wait_for()
        vus += p.evaluate(mesures.EXEMPLES)
        self.assertGreater(len(vus), 4)
        self.assertEqual([v for v in vus if v["ratio"] < 4.5], [])

    def test_les_noms_de_programmes_tiennent_dans_les_listes(self):
        p = self.page
        p.goto("/programme")
        liste = p.get_by_label("Programme", exact=True)
        expect(liste).to_be_visible()
        noms = liste.locator("option").all_text_contents()
        self.assertEqual(len(noms), len(PROGS))
        self.assertEqual(len(set(noms)), len(noms))                       # raccourcis, ils restent distincts
        liste.select_option("intelaka")
        expect(p.get_by_text(pname("intelaka"), exact=True).first).to_be_visible()      # le nom complet est écrit sous la liste
        self.to_the_routes()
        for page in (None, "/programme"):
            if page:
                p.goto(page)
                expect(liste).to_be_visible()
            p.set_viewport_size({"width": 390, "height": 844})
            self.assertEqual(p.evaluate(mesures.LISTES), [], page or "/objectif")

    def test_les_cadres_et_les_badges_respirent(self):
        p = self.page
        self.to_the_routes()
        for width in (1280, 390):
            p.set_viewport_size({"width": width, "height": 844})
            avant, cadre = p.locator("fieldset.radios").last.bounding_box(), p.locator("fieldset.prefer").bounding_box()
            self.assertGreaterEqual(cadre["y"] - avant["y"] - avant["height"], 16)
            serres = p.evaluate("""() => [...document.querySelectorAll('.routes li > p')].flatMap((e) => {
              const b = [...e.querySelectorAll('.badge')].map((x) => x.getBoundingClientRect())
              return b.flatMap((x, i) => b.slice(i + 1).filter((y) => y.top >= x.bottom - 2 && y.top - x.bottom < 4).map((y) => y.top - x.bottom)) })""")
            self.assertEqual(serres, [])
            self.assertGreater(len(re.findall(r"\d\s\d{3}\s\d{3}", p.locator("main").inner_text())), 3)
            self.assertEqual(p.evaluate(mesures.MONTANTS, "main"), [], width)          # « 1 600 000 MAD » reste d'un seul tenant

    def test_recommencer_a_zero_sans_reglages_avances(self):
        p = self.page
        for page in ("/dossier", "/envoi"):
            p.goto(page)
            bouton = p.get_by_role("button", name="Recommencer à zéro")
            expect(bouton).to_be_visible()                                # sans rien déplier
            expect(p.get_by_text("Réglages avancés")).to_have_count(0)
            for width in (1280, 390):
                p.set_viewport_size({"width": width, "height": 844})
                self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width)
                self.shot(f"recommencer{page.replace('/', '-')}-{width}")
        appels = []
        p.on("request", lambda r: appels.append(r.url) if r.url.endswith("/session/reset") else None)
        p.once("dialog", lambda d: d.dismiss())
        bouton.click()
        self.assertEqual(appels, [])                                      # refusé : rien n'est effacé
        self.assertTrue(p.url.endswith("/envoi"))
        p.once("dialog", lambda d: d.accept())
        bouton.click()
        p.wait_for_url(re.compile(r"/$"))
        self.assertEqual(len(appels), 1)


if __name__ == "__main__":
    unittest.main()
