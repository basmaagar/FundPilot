"""L'habillage « Médina » dans un vrai navigateur : largeur, mouvement réduit, valeurs masquées, textes. Même montage que api/test_e2e.py
(moteurs d'image remplacés, clés et n8n vidés, identité synthétique, aucune vraie photo).
Avant :  cd web ; npm run build        Lancer, depuis la racine :  python -m unittest web.tests.test_medina"""
import json
import re
import unittest

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from dossier import sample
from services import texts

ROUTES = ("/", "/programme", "/objectif", "/identite", "/dossier", "/envoi", "/suivi")
SMALL = """() => [...document.querySelectorAll('button, summary, nav a, a.button, a.mark, select, input:not([type=checkbox]):not([type=radio]):not([type=file])')]
  .filter((e) => e.getClientRects().length && e.getBoundingClientRect().height < 43.5).map((e) => e.outerHTML.slice(0, 90))"""
MOVING = "() => document.getAnimations().filter((a) => a.playState === 'running').length"


@unittest.skipUnless((E.ROOT / "web" / "dist" / "index.html").exists(), "interface non construite (cd web ; npm run build)")
class TestMedina(unittest.TestCase):
    setUp, shot, click, to_the_dossier = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click", "to_the_dossier"))
    fill_the_fiche, built = E.TestJourney.fill_the_fiche, E.TestJourney.built

    def fits(self, where):
        p = self.page
        for width in (1280, 390):
            p.set_viewport_size({"width": width, "height": 850})
            self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width, f"{where} à {width} px")
            self.assertEqual(p.evaluate(SMALL), [], f"cibles trop petites : {where} à {width} px")
            self.shot(f"w-{where.strip('/').replace('/', '-') or 'accueil'}-{width}")
        p.set_viewport_size({"width": 1280, "height": 900})

    def test_every_screen_fits_and_says_nothing_forbidden(self):
        p = self.page
        for route in ROUTES:
            p.goto(route)
            expect(p.get_by_role("heading", level=1)).to_be_visible()
            p.wait_for_load_state("networkidle")
            self.fits(route)
            self.assertNotRegex(p.inner_text("body"), re.compile(r"100\s*% automatis|aucune question|perspectives", re.I))
            steps = p.locator(".steps li")
            if steps.count():                               # les cinq étapes restent sur une ligne
                p.set_viewport_size({"width": 390, "height": 850})
                self.assertEqual(len({round(b["y"]) for b in (steps.nth(i).bounding_box() for i in range(5))}), 1)
        self.assertEqual((self.problems, self.outside), ([], []))

    def test_the_home_page_lists_the_programmes_of_the_knowledge_base(self):
        p = self.page
        p.goto("/")
        expect(p.locator(".marquee")).to_be_visible()
        names = p.locator(".marquee ul").first.locator("li").all_text_contents()
        self.assertEqual(names, [texts.pname(pid) for pid in texts.PROGS])
        expect(p.get_by_role("heading", name=f"Les {len(texts.PROGS)} programmes")).to_be_visible()
        top = p.locator('.paper[data-at="0"] b')
        first = top.text_content()
        expect(top).not_to_have_text(first, timeout=6000)    # la carte du dessus est passée derrière
        place = lambda: p.locator(".marquee").evaluate("e => e.getBoundingClientRect().x")
        p.locator(".band").hover()                           # le curseur sur la bande arrête tout
        p.wait_for_timeout(700)
        first, x = top.text_content(), place()
        p.wait_for_timeout(4600)
        self.assertEqual((top.text_content(), place()), (first, x))
        p.get_by_role("heading", level=1).hover()            # il la quitte : tout reprend
        p.wait_for_timeout(500)
        self.assertNotEqual(place(), x)
        expect(top).not_to_have_text(first, timeout=6000)

    def test_reduced_motion_stops_everything(self):
        p = self.page
        p.emulate_media(reduced_motion="reduce", color_scheme="dark")
        p.goto("/")
        top = p.locator('.paper[data-at="0"] b')
        first = top.text_content()
        self.assertEqual(p.locator(".marquee ul").count(), 1)
        self.assertEqual(p.evaluate("[getComputedStyle(document.body).backgroundColor, getComputedStyle(document.documentElement).colorScheme]"),
                         ["rgb(245, 239, 228)", "light only"])       # un navigateur en mode sombre ne l'assombrit pas
        last = p.locator(".marquee li").last.bounding_box()  # tous les programmes sont visibles sans défilement
        self.assertLessEqual(last["x"] + last["width"], 1280)
        self.fits("/mouvement-reduit")
        p.wait_for_timeout(4600)                            # au-delà des 3,8 s
        self.assertEqual((top.text_content(), p.evaluate(MOVING)), (first, 0))

    def test_identity_values_stay_masked_until_asked(self):
        p, data = self.page, sample.SAMPLE_IDENTITY["data"]
        logged = []
        p.on("console", lambda m: logged.append(m.text))
        self.to_the_dossier(status=False)
        p.get_by_role("link", name="Identité").click()
        p.get_by_role("tab", name="Téléverser des photos").click()   # « Continuer » a effacé les images : on relit la carte
        for side in ("Recto", "Verso"):
            p.get_by_label(re.compile(side)).set_input_files({"name": side + ".jpg", "mimeType": "image/jpeg", "buffer": self.jpg})
        self.click("Lire la carte")
        field = p.get_by_label("Nom", exact=True)
        expect(field).to_have_value(data["last_name"])
        security = "e => getComputedStyle(e).webkitTextSecurity"
        self.assertEqual(field.evaluate(security), "disc")
        expect(p.get_by_text("Champs reconnus · valeurs masquées")).to_be_visible()
        expect(p.locator(".scan-head")).to_contain_text("Données confirmées" if p.get_by_text("Données confirmées.", exact=True).count() else "Carte lue")
        expect(p.locator(".specimen-card")).to_contain_text("SPÉCIMEN")      # la carte dessinée est marquée comme fictive
        self.click("Confirmer les données")
        p.get_by_label(re.compile(": selfie")).set_input_files({"name": "selfie.jpg", "mimeType": "image/jpeg", "buffer": self.jpg})
        p.get_by_text("Détail du résultat").click()
        expect(p.locator("pre").filter(has_text="VERIFIED")).to_be_visible()
        shown = p.inner_text("body")
        for key in ("last_name", "first_name", "birth_date", "id_number", "address"):
            if data.get(key):
                self.assertNotIn(str(data[key]), shown)
                self.assertNotIn(str(data[key]), json.dumps(logged))
        self.fits("/identite-lue")
        self.click("Afficher les valeurs pour les vérifier")
        self.assertEqual(field.evaluate(security), "none")
        self.click("Confirmer les données")
        self.assertEqual(field.evaluate(security), "disc")   # masquées de nouveau

    def test_the_built_dossier_the_switch_and_the_tracker_on_both_widths(self):
        p = self.page
        self.to_the_dossier()
        self.fill_the_fiche()
        expect(p.locator(".papers li").first).to_contain_text("En attente")
        self.click("Construire le dossier")
        self.built()
        n = p.locator(".papers li").count()
        expect(p.locator(".papers").get_by_text(f"{n} sur {n}", exact=True)).to_be_visible()
        p.get_by_text("Textes réutilisables", exact=True).click()
        reuse = p.get_by_role("switch", name="Réutiliser : Description du projet")
        text = p.get_by_role("textbox", name="Description du projet", exact=True)
        kept = text.input_value()
        reuse.click()
        expect(reuse).to_have_attribute("aria-checked", "true")
        reuse.click()
        expect(reuse).to_have_attribute("aria-checked", "false")
        expect(text).to_have_value(kept)                     # désactiver n'efface pas ce qui est à l'écran
        self.fits("/dossier-construit")
        p.get_by_role("link", name="Suivi").click()
        expect(p.locator(".line li")).to_have_count(6)
        self.fits("/suivi-rempli")

    def test_the_routes_carry_a_status_a_source_and_a_filter(self):
        p = self.page
        p.goto("/objectif")
        p.get_by_role("button", name=re.compile("équip", re.I)).first.click()
        p.get_by_role("button", name="Société (SARL)").click()
        profile = p.get_by_role("complementary", name="Votre profil")
        expect(profile.get_by_text("Société (SARL)")).to_be_visible()
        self.click("Retour")                                 # la réponse reprise quitte le profil
        expect(profile.get_by_text("Société (SARL)")).to_have_count(0)
        p.get_by_role("button", name="Société (SARL)").click()
        for label, value in (("Coût total", "2000000"), ("Part que vous", "400000"), ("Il y a combien", "2"), ("Chiffre d’affaires", "1500000")):
            p.get_by_label(re.compile("^" + label)).fill(value)
        self.click("Continuer")
        p.get_by_role("button", name=re.compile("^Montant le plus élevé")).click()
        self.fits("/objectif-question")
        self.click("Voir mes pistes maintenant")
        cards = p.locator(".routes > li")
        expect(cards.first).to_be_visible()
        for i in range(cards.count()):
            self.assertRegex(cards.nth(i).inner_text(), r"Admissible|À vérifier|Non admissible")
            self.assertGreater(cards.nth(i).locator(".cite a").count(), 0)
        self.fits("/objectif-pistes")
        p.get_by_role("button", name=re.compile("^.? ?Non admissible")).click()
        self.assertEqual(p.locator(".routes > li.ineligible").count(), cards.count())
        self.click("EN")
        expect(p.get_by_text("not found in the knowledge base")).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
