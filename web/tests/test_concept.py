"""La page « Le concept » et l'entrée du site, dans un vrai navigateur, sur la construction normale (web/dist). Même montage que api/test_e2e.py
(clés et n8n vidés, aucune vraie photo).
Avant :  cd web ; npm run build        Lancer, depuis la racine :  python -m unittest web.tests.test_concept"""
import json
import re
import unittest

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from services import texts
from web.tests.test_medina import MOVING, SMALL

KEYS = "() => Object.entries(localStorage)"
CHAPTERS = {"piste": "La piste", "preuve": "La preuve", "dossier": "Le dossier", "depot": "Le dépôt", "attente": "L’attente"}
BLOCKED = "Object.defineProperty(window, 'localStorage', {get() { throw new DOMException('refusé', 'SecurityError') }})"
FULL = "Storage.prototype.setItem = () => { throw new DOMException('plein', 'QuotaExceededError') }"


@unittest.skipUnless((E.ROOT / "web" / "dist" / "index.html").exists(), "interface non construite (cd web ; npm run build)")
class TestConcept(unittest.TestCase):
    setUp, shot, click = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click"))

    def at(self, path):
        expect(self.page).to_have_url(re.compile(re.escape(self.base + path) + "$"))

    def home(self):
        expect(self.page.get_by_role("button", name="Trouver la meilleure piste")).to_be_visible()
        self.page.wait_for_load_state("networkidle")
        self.at("/")

    def concept(self):
        expect(self.page.get_by_role("heading", level=1)).to_have_text(re.compile("^Vous avez un projet"))
        self.at("/concept")

    def quiet(self):
        self.assertEqual((self.problems, self.outside), ([], []))

    def test_the_first_visit_then_the_next_ones(self):
        p = self.page
        p.goto("/")
        self.concept()
        self.assertEqual(p.evaluate(KEYS), [])               # rien n'est posé avant « Commencer »
        p.get_by_role("link", name="Accueil").click()        # l'accueil reste accessible : pas de boucle
        self.home()
        p.goto("/")                                          # toujours pas commencé : la page est proposée de nouveau
        self.concept()
        self.click("Commencer")
        self.at("/objectif")
        expect(p.locator(".steps [aria-current=step]")).to_contain_text("Choix")
        self.assertEqual(p.evaluate(KEYS), [["fundpilot.visited", "1"]])
        self.assertEqual(p.evaluate("[sessionStorage.length, document.cookie]"), [0, ""])
        p.goto("/")
        self.home()
        expect(p.get_by_role("button", name="Reprendre")).to_have_count(0)      # rien à reprendre
        self.quiet()

    def test_an_application_in_the_tracker_is_not_a_first_visit(self):
        p = self.page
        p.route("**/api/tracker", lambda r: r.fulfill(json={"applications": [{"programme_id": "intelaka"}], "outcomes": [], "note_max": 1}))
        p.goto("/")
        self.home()
        expect(p.get_by_role("button", name="Reprendre où j’en étais")).to_be_visible()
        self.assertEqual(p.evaluate(KEYS), [])

    def test_the_home_page_resumes_the_goal(self):
        p = self.page
        p.goto("/objectif")
        p.locator("main button").first.wait_for()
        choice = json.loads(p.evaluate("fetch('/api/goal').then((r) => r.text())"))["options"][0]["label"]
        p.get_by_text(choice, exact=True).first.click()
        p.wait_for_function("fetch('/api/goal').then((r) => r.json()).then((v) => !!v.goal_label)")
        p.get_by_role("link", name="Accueil").click()
        self.click("Reprendre où j’en étais")
        self.at("/objectif")

    def test_without_storage_the_home_page_simply_shows(self):
        for name, script in (("refusé", BLOCKED), ("plein", FULL)):
            with self.subTest(name):
                self.page = p = self.page.context.browser.new_context(base_url=self.base).new_page()
                p.set_default_timeout(15000)
                p.on("pageerror", lambda e: self.problems.append(str(e)))
                p.add_init_script(script)
                moves = []
                p.on("framenavigated", lambda f: moves.append(f.url))
                p.goto("/")
                self.home()
                p.wait_for_timeout(500)
                self.assertEqual(set(moves), {self.base + "/"})
                self.assertLessEqual(len(moves), 2)          # l'ouverture, et le routeur qui note sa position : pas de boucle
                p.goto("/concept")
                self.click("Commencer")                      # fonctionne aussi sans pouvoir poser la clé
                self.at("/objectif")
                p.get_by_role("link", name="Accueil").click()
                self.home()
        self.quiet()

    def test_if_the_tracker_fails_the_home_page_shows(self):
        self.page.route("**/api/tracker", lambda r: r.fulfill(status=500, json={"error": "panne"}))
        self.page.goto("/")
        self.home()

    def test_a_deep_link_is_never_redirected(self):
        p = self.page
        for path in ("/programme", "/programme/piste", "/objectif", "/identite", "/dossier", "/envoi", "/suivi"):
            p.goto(path)
            expect(p.get_by_role("heading", level=1)).to_be_visible()
            p.wait_for_load_state("networkidle")
            self.at(path)
        p.get_by_role("link", name="Accueil").click()        # ni en revenant à l'accueil depuis un écran
        self.home()

    def test_the_anchors_open_their_chapter(self):
        p = self.page
        for anchor, title in CHAPTERS.items():
            p.goto("about:blank")
            p.goto("/concept#" + anchor)
            expect(p.get_by_role("heading", name=title, exact=True)).to_be_in_viewport()
            self.assertEqual(p.evaluate("document.activeElement.id"), anchor)
        self.quiet()

    def test_the_permanent_links(self):
        p = self.page
        for path in ("/programme", "/objectif", "/identite", "/dossier", "/envoi", "/suivi", "/concept"):
            p.goto(path)
            for where in ("header", "footer"):
                expect(p.locator(where).get_by_role("link", name="Comment ça marche")).to_have_attribute("href", "/concept")
            self.assertEqual(p.locator("nav, .steps").get_by_text("Comment ça marche").count(), 0)      # ni un onglet, ni une étape
        p.goto("/programme")
        p.locator("footer").get_by_role("link", name="Comment ça marche").click()
        self.concept()
        self.assertEqual(p.evaluate("scrollY"), 0)

    def test_the_identity_step_explains_the_scan_without_losing_anything(self):
        p = self.page
        p.goto("/identite")
        expect(p.get_by_text("Votre CIN reste chez vous.")).to_be_visible()
        consent = p.get_by_label(re.compile("^J'accepte que FundPilot"))
        consent.click()
        expect(consent).to_be_checked()
        p.get_by_role("tab", name="Téléverser des photos").click()
        p.get_by_label(re.compile("Recto")).set_input_files({"name": "recto.jpg", "mimeType": "image/jpeg", "buffer": self.jpg})
        state = lambda: p.evaluate("fetch('/api/identity').then((r) => r.json()).then((v) => v.uploaded)")
        p.wait_for_function("fetch('/api/identity').then((r) => r.json()).then((v) => v.uploaded.length === 1)")
        with p.expect_popup() as tab:
            p.get_by_role("link", name="Pourquoi ce scan ?").click()
        expect(tab.value.get_by_role("heading", name="La preuve", exact=True)).to_be_in_viewport()
        tab.value.wait_for_load_state("networkidle")
        real = p.evaluate("fetch('/api/identity').then((r) => r.json())")
        for store, shown in (("mémoire du serveur", 1), ("S3Store", 0)):       # la mémoire est le cas normal de l'application
            other = p.context.new_page()
            other.route("**/api/session/open", lambda r: r.fulfill(json={}))
            other.route("**/api/identity", lambda r: r.fulfill(json={**real, "store": store}))
            other.goto("/identite")
            expect(other.get_by_role("link", name="Pourquoi ce scan ?")).to_be_visible()
            expect(other.get_by_text("Votre CIN reste chez vous.")).to_have_count(shown)
            other.close()
        self.assertEqual(state(), ["front"])                 # la photo déjà fournie est toujours là
        expect(p.get_by_label(re.compile("^J’autorise aussi l’envoi"))).to_have_count(0)     # plus aucun envoi à Gemini n'est proposé
        self.assertNotIn("Gemini", p.inner_text("body"))
        expect(p.get_by_text("Votre CIN reste chez vous.")).to_have_count(1)
        self.quiet()

    def test_the_sending_step_reminds_of_the_approval(self):
        self.page.goto("/envoi")
        expect(self.page.get_by_text("Rien ne part sans votre accord.")).to_be_visible()

    def test_the_page_calls_no_api_and_says_only_what_is_known(self):
        p, calls = self.page, []
        p.on("request", lambda r: calls.append(r.url) if "/api/" in r.url else None)
        p.goto("/concept")
        self.concept()
        p.wait_for_load_state("networkidle")
        self.assertEqual(calls, [])                          # un onglet ouvert depuis l'étape Identité n'y efface rien
        text = p.inner_text("body")
        self.assertNotRegex(text, re.compile(r"100\s*% automatis|aucune question|perspectives|ce qui vient après|sara", re.I))
        self.assertNotRegex(text, re.compile("aide en ligne", re.I))
        self.assertIn("aucune image d’identité n’est envoyée à un modèle", text)
        delays = [(v["name"], v["delai"]) for v in texts.PROGS.values() if v.get("delai") and v["delai"]["days"]]
        known = {str(d["days"]) for _, d in delays}
        self.assertEqual(set(re.findall(r"(\d+)\s*jours", text)), known)
        for name, d in delays:                               # chaque délai dit ce qu'il mesure, et cite sa source
            self.assertIn(f"{name} ({d['quoi']['fr']} : ~{d['days']} jours)", text)
            self.assertIn(texts.SOURCES[d["source"]]["url"], p.eval_on_selector_all("#attente a", "l => l.map((a) => a.href)"))
        self.assertIn("Les exemples sont fictifs. Identités synthétiques uniquement sur la version hébergée.", text)
        self.assertEqual(p.locator(".steps").count(), 0)     # ce n'est pas une étape
        self.quiet()

    def test_it_fits_on_a_computer_and_a_phone(self):
        p = self.page
        p.goto("/concept")
        self.concept()
        for width in (1280, 390):
            p.set_viewport_size({"width": width, "height": 844})
            self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width)
            self.assertEqual(p.evaluate(SMALL), [])
            self.shot(f"concept-{width}")

    def test_the_zellige_the_questions_and_the_specimen_move_each_in_its_own_time(self):
        p = self.page
        p.goto("/concept")
        self.concept()
        css = lambda where, *keys: p.eval_on_selector_all(where, "(l, k) => l.map((e) => { const s = getComputedStyle(e); return k.map((x) => s[x]) })", list(keys))
        self.assertEqual(css(".opening", "animationName", "animationDuration", "animationTimingFunction", "animationIterationCount"), [["zellige", "30s", "linear", "infinite"]])
        bubbles = css(".bubbles li", "animationDuration", "animationDelay", "backgroundColor")
        for i in (0, 1):                                     # une durée et un délai différents par question
            self.assertEqual(len({b[i] for b in bubbles}), len(bubbles))
        self.assertTrue(all(4 <= float(b[0][:-1]) <= 7 for b in bubbles))
        self.assertEqual({b[2] for b in bubbles}, {"rgb(242, 181, 58)", "rgba(31, 21, 48, 0.88)"})
        proof = p.locator("#preuve")
        expect(proof.locator(".specimen-card")).to_contain_text("SPÉCIMEN")
        expect(proof.locator(".reads li")).to_have_text([re.compile(x + " reconnu") for x in ("Nom", "Prénom", "N° de carte")])
        self.assertEqual(css("#preuve .viseur hr", "animationName", "animationDuration"), [["balayage", "2.4s"]])
        for width in (1280, 390):                            # le cadre tient sous l'arche, sans couper la carte
            p.set_viewport_size({"width": width, "height": 844})
            card, frame, scene = (proof.locator(x).bounding_box() for x in (".specimen-card", ".viseur", ".scene"))
            for inner, outer in ((card, frame), (frame, scene)):
                self.assertGreaterEqual(inner["x"], outer["x"])
                self.assertLessEqual(inner["x"] + inner["width"], outer["x"] + outer["width"])
                self.assertLessEqual(inner["y"] + inner["height"], outer["y"] + outer["height"])
        self.quiet()

    def test_reduced_motion_stops_everything(self):
        p = self.page
        p.goto("/concept")
        self.concept()
        self.assertGreater(p.evaluate(MOVING), 0)            # les bulles dérivent
        p.locator(".opening").hover()
        p.wait_for_timeout(300)
        self.assertEqual(p.evaluate("document.querySelectorAll('.bubbles li').length - [...document.querySelectorAll('.bubbles li')].filter((e) => getComputedStyle(e).animationPlayState === 'paused').length"), 0)
        p.emulate_media(reduced_motion="reduce")
        p.reload()
        self.concept()
        self.assertEqual(p.evaluate("document.getAnimations().length"), 0)
        for box in p.locator(".scene, .words").all():        # tout est visible sans défiler
            self.assertEqual(box.evaluate("e => getComputedStyle(e).opacity"), "1")


if __name__ == "__main__":
    unittest.main()
