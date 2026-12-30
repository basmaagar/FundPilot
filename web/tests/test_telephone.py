"""La page du téléphone (dist/telephone.html), servie par le vrai serveur de transfert (storage/handoff.py) : mêmes jetons, mêmes envois.
L'image est un dessin marqué « SPÉCIMEN » ; aucun appel hors de ce serveur.
Écrans d'iPhone et de Pixel émulés dans Edge ou Chrome (taille, tactile, agent) : ce n'est pas Safari.
Avant :  cd web ; npm run build        Lancer, depuis la racine :  python -m unittest web.tests.test_telephone"""
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import expect, sync_playwright

from storage.handoff import Handoff
from storage.pages import NOT_BUILT
from storage.memory import MemoryStore
from storage.vault import Vault, new_session_id
from submitter.browser import launch

PAGE = Path(__file__).resolve().parents[1] / "dist" / "telephone.html"
SHOTS = os.environ.get("FUNDPILOT_E2E_SHOTS")
PHONES = ("iPhone 15", "Pixel 8")
LUM = """() => { // textes : taille d'au moins 15 px et contraste AA avec le premier fond opaque
  const rgb = (c) => (c.match(/[\\d.]+/g) || []).map(Number)
  const lum = (c) => { const [r, g, b] = c.map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4 }); return .2126 * r + .7152 * g + .0722 * b }
  const bad = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  while (walk.nextNode()) {
    const e = walk.currentNode.parentElement, s = getComputedStyle(e)
    if (!walk.currentNode.data.trim() || !e.getClientRects().length || e.closest('.sr, script, noscript')) continue
    let b = e; while (b && (rgb(getComputedStyle(b).backgroundColor)[3] ?? 1) === 0) b = b.parentElement
    const [x, y] = [lum(rgb(s.color).slice(0, 3)), lum(rgb(getComputedStyle(b || document.body).backgroundColor).slice(0, 3))].sort((p, q) => q - p)
    const ratio = (x + .05) / (y + .05)
    if (parseFloat(s.fontSize) < 15 || ratio < 4.5) bad.push([walk.currentNode.data.trim().slice(0, 40), s.fontSize, ratio.toFixed(2)])
  }
  return bad }"""


CARDS = {}


def draw_specimen(browser, name):
    """Une fausse carte, sans aucune donnée : le mot SPÉCIMEN et des traits."""
    page = browser.new_page(viewport={"width": 1586, "height": 1000})
    page.set_content(f"""<body style="margin:0;background:#E4DEFA;font:90px sans-serif;color:#1F1530"><div style="margin:40px;height:760px;border:8px solid #5B45D6;padding:70px">
      <b style="font-size:150px">SPÉCIMEN</b><br>{name}, dessin fictif<hr style="border:20px solid #DCCFBA"><hr style="border:20px solid #DCCFBA;margin-right:400px"></div>""")
    data = page.screenshot(type="jpeg", quality=90)
    page.close()
    return data


def specimen(name):
    return {"name": name + ".jpg", "mimeType": "image/jpeg", "buffer": CARDS[name]}


@unittest.skipUnless(PAGE.exists(), "interface non construite (cd web ; npm run build)")
class TestTelephone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = launch(cls.pw)
        cls.addClassCleanup(cls.browser.close)
        CARDS.update({n: draw_specimen(cls.browser, n) for n in ("RECTO", "VERSO", "SELFIE")})

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.vault = Vault(MemoryStore(), 1800, Path(self.tmp.name) / "audit.jsonl")
        self.h = Handoff(self.vault, "127.0.0.1", 0, "127.0.0.1", self.tmp.name + "/k", page=PAGE.read_text(encoding="utf-8")).start()
        self.addCleanup(self.h.stop)
        self.sid = new_session_id()
        self.vault.record_consent(self.sid)
        self.outside, self.logged = [], []

    def open(self, device="iPhone 15", go=True, **options):
        spec = {k: v for k, v in self.pw.devices[device].items() if k != "default_browser_type"}
        ctx = self.browser.new_context(**{**spec, **options})
        self.addCleanup(ctx.close)
        self.p = ctx.new_page()
        self.p.set_default_timeout(15000)
        self.p.on("request", lambda r: None if r.url.startswith((self.h.base_url(), "data:", "blob:")) else self.outside.append(r.url))
        self.p.on("console", lambda m: self.logged.append(m.text))
        self.p.on("pageerror", lambda e: self.logged.append(str(e)))
        if go:
            self.p.goto(self.h.create_link(self.sid))
        return self.p

    def title(self, text):
        h = self.p.get_by_role("heading", level=1)
        expect(h).to_have_text(text)
        expect(h).to_be_focused()                            # annoncé par un lecteur d'écran

    def pick(self, button, file):
        with self.p.expect_file_chooser() as got:
            self.p.get_by_role("button", name=button, exact=True).click()
        got.value.set_files(file)
        return got.value.element

    def sound(self, name):
        """Pas de défilement horizontal, boutons larges et hauts, textes lisibles."""
        p, size = self.p, self.p.viewport_size
        for width in (360, 390, 430):
            p.set_viewport_size({"width": width, "height": size["height"]})
            self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width, name)
            inner = p.locator("#app").evaluate("e => e.clientWidth - parseFloat(getComputedStyle(e).paddingLeft) * 2")
            for b in p.get_by_role("button").all():
                box = b.bounding_box()
                self.assertGreaterEqual(box["height"], 52, name)
                self.assertAlmostEqual(box["width"], inner, delta=1)
            if SHOTS:
                p.screenshot(path=str(Path(SHOTS) / f"tel-{name}-{width}.png"), full_page=True)
        self.assertEqual(p.evaluate(LUM), [], name)
        p.set_viewport_size(size)

    def test_the_network_test_and_the_page_not_built_wear_the_interface_style(self):
        for path, page, code, title in (("/ping", None, 200, "Connecté"), ("/c/x.y", NOT_BUILT, 503, "Page du téléphone non construite")):
            with self.subTest(title):
                self.h.page = page or self.h.page
                p = self.open(go=False)
                self.assertEqual(p.goto(self.h.base_url() + path).status, code)
                expect(p.get_by_role("heading", level=1)).to_have_text(title)
                for width in (360, 390, 430):
                    p.set_viewport_size({"width": width, "height": 844})
                    self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width)
                    if SHOTS:
                        p.screenshot(path=str(Path(SHOTS) / f"tel-{'ping' if code == 200 else 'non-construite'}-{width}.png"))
                self.assertEqual(p.evaluate("document.fonts.ready.then(() => [document.fonts.check('500 32px \"Cormorant Garamond\"'), document.fonts.check('400 16px \"Hanken Grotesk\"'), getComputedStyle(document.body).backgroundColor])"),
                                 [True, True, "rgb(245, 239, 228)"])
                self.assertEqual(p.evaluate(LUM), [])
        self.assertEqual((self.outside, [m for m in self.logged if "503" not in m]), ([], []))

    def test_front_check_back_done_on_an_iphone_and_a_pixel(self):
        for device in PHONES:
            with self.subTest(device):
                self.vault.purge_session(self.sid)
                p = self.open(device)
                self.title("Photographiez le recto de votre carte.")
                expect(p.get_by_text("Photo envoyée à votre ordinateur seulement")).to_be_visible()
                box = p.locator(".frame").bounding_box()
                self.assertAlmostEqual(box["width"] / box["height"], 1.586, delta=.01)
                self.sound("1-recto")
                shot = self.pick("Prendre la photo", specimen("RECTO"))
                self.assertEqual(shot.get_attribute("capture"), "environment")
                self.title("Elle est nette ?")
                self.assertGreater(p.get_by_role("img", name="Votre photo du recto").evaluate("async e => (await e.decode(), e.naturalWidth)"), 0)
                self.assertEqual(self.vault.received(self.sid), [])        # rien ne part avant l'accord
                self.sound("2-verifier")
                p.get_by_role("button", name="Reprendre").click()
                self.title("Photographiez le recto de votre carte.")
                self.pick("Prendre la photo", specimen("RECTO"))
                p.get_by_role("button", name="Utiliser cette photo").click()
                self.title("Photographiez le verso de votre carte.")
                self.assertEqual(self.vault.received(self.sid), ["front"])
                gallery = self.pick("Choisir dans la galerie", specimen("VERSO"))
                self.assertIsNone(gallery.get_attribute("capture"))
                p.get_by_role("button", name="Utiliser cette photo").click()
                self.title("Photos envoyées.")
                expect(p.get_by_text("Vous pouvez revenir sur votre ordinateur.")).to_be_visible()
                expect(p.get_by_text("Cette page peut être fermée. Les photos ne sont pas gardées sur ce téléphone par FundPilot. Une photo choisie dans votre galerie y reste.")).to_be_visible()
                self.sound("5-termine")
                self.assertEqual(self.vault.received(self.sid), ["front", "back"])
                self.assertTrue(self.vault.get_image_bytes(self.sid, "front").startswith(b"\xff\xd8\xff"))
                # rien ne reste dans le navigateur
                self.assertEqual(p.evaluate("async () => [localStorage.length, sessionStorage.length, document.cookie, (await indexedDB.databases()).length, document.querySelectorAll('img').length, camera.value + gallery.value]"),
                                 [0, 0, "", 0, 0, ""])
        self.assertEqual((self.outside, self.logged), ([], []))

    def test_the_selfie_stays_possible_and_a_second_visit_resumes(self):
        p = self.open("Pixel 8", go=False)
        for slot, name in (("front", "RECTO"), ("back", "VERSO")):
            self.vault.put_image(self.sid, slot, CARDS[name])
        p.goto(self.h.create_link(self.sid))
        self.title("Photos envoyées.")
        p.get_by_role("button", name="Ajouter un selfie (facultatif)").click()
        self.title("Ajoutez votre selfie.")
        expect(p.get_by_role("img", name=re.compile("^Anneau de progression")).locator("rect.cours")).to_have_count(48)      # le même anneau, de face
        expect(p.get_by_role("img", name="Dessin d’un visage de face").locator(".meridien")).to_have_count(6)
        expect(p.locator(".consigne")).to_have_text("Gardez la tête droite, bien en face")
        self.sound("6-selfie")
        self.assertEqual(self.pick("Prendre la photo", specimen("SELFIE")).get_attribute("capture"), "user")
        p.get_by_role("button", name="Utiliser cette photo").click()
        self.title("Photos envoyées.")
        self.assertEqual(self.vault.received(self.sid), ["front", "back", "selfie"])

    def test_an_expired_link_says_what_to_do(self):
        for device in PHONES:
            with self.subTest(device):
                p = self.open(device, go=False)
                p.route("**/api/slots/**", lambda r: (time.sleep(4.2), r.continue_()))
                p.goto(self.h.create_link(self.sid, ttl_s=3))    # valable à l'ouverture, expiré à la première demande
                self.title("Ce lien a expiré.")
                expect(p.get_by_role("alert")).to_have_text("Retournez sur votre ordinateur et scannez un nouveau code.")
                self.sound("7-expire")
                p.unroute("**/api/slots/**")
                r = p.goto(self.h.create_link(self.sid, ttl_s=-5))   # déjà expiré quand on scanne
                self.assertEqual(r.status, 403)
                self.title("Ce lien a expiré.")

    def test_a_link_that_expires_before_the_upload(self):
        old = self.vault.store.presigned_upload
        with mock.patch.object(self.vault.store, "presigned_upload", lambda key, ttl_s: old(key, ttl_s=-5)):
            p = self.open()
            self.pick("Prendre la photo", specimen("RECTO"))
            p.get_by_role("button", name="Utiliser cette photo").click()
            self.title("Ce lien a expiré.")
        self.assertEqual(self.vault.received(self.sid), [])

    def test_a_failed_upload_keeps_the_photo_until_the_retry(self):
        for device in PHONES:
            with self.subTest(device):
                self.vault.purge_session(self.sid)
                p = self.open(device)
                self.pick("Prendre la photo", specimen("RECTO"))
                p.route("**/upload/**", lambda r: r.abort())
                p.get_by_role("button", name="Utiliser cette photo").click()
                self.title("Envoi vers votre ordinateur…")
                self.sound("3-envoi")
                self.title("La photo n’est pas partie.")
                self.sound("4-echec")
                self.assertEqual(self.vault.received(self.sid), [])
                p.unroute("**/upload/**")
                p.get_by_role("button", name="Réessayer").click()        # sans reprendre la photo
                self.title("Photographiez le verso de votre carte.")
                self.assertEqual(self.vault.received(self.sid), ["front"])

    def test_no_network_wrong_file_heavy_file_and_blocked_camera(self):
        p = self.open("Pixel 8", go=False)
        p.route("**/api/slots/**", lambda r: r.abort())
        p.goto(self.h.create_link(self.sid))
        self.title("Votre ordinateur ne répond pas.")
        p.unroute("**/api/slots/**")
        p.get_by_role("button", name="Réessayer").click()
        self.title("Photographiez le recto de votre carte.")
        p.get_by_role("button", name="L’appareil photo ne s’ouvre pas ?").click()
        expect(p.get_by_role("alert")).to_contain_text("autorisez l’appareil photo")
        self.sound("8-camera")
        self.pick("Choisir dans la galerie", {"name": "x.heic", "mimeType": "image/heic", "buffer": b"pas une image"})
        self.title("Ce fichier n’est pas une photo lisible.")
        # l'en-tête d'un JPEG, puis 9 Mo que le téléphone ne sait pas décoder
        self.pick("Choisir dans la galerie", {"name": "x.jpg", "mimeType": "image/jpeg", "buffer": b"\xff\xd8\xff" + bytes(9 * 1024 * 1024)})
        self.title("Cette photo est trop lourde.")
        self.sound("9-lourde")
        p.locator("#camera").dispatch_event("cancel")
        expect(p.get_by_role("status")).to_contain_text("Aucune photo n’a été prise.")
        self.assertEqual(self.vault.received(self.sid), [])

    def test_reduced_motion_and_dark_mode(self):
        p = self.open(reduced_motion="reduce", color_scheme="dark")
        self.title("Photographiez le recto de votre carte.")
        moving = "document.getAnimations().length"
        self.assertEqual(p.evaluate(moving), 0)
        self.assertEqual(p.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(245, 239, 228)")
        self.assertEqual(p.evaluate("getComputedStyle(document.documentElement).colorScheme"), "light only")
        self.assertEqual(p.evaluate(LUM), [])
        for name in ("RECTO", "VERSO"):
            self.pick("Prendre la photo", specimen(name))
            p.get_by_role("button", name="Utiliser cette photo").click()
        self.title("Photos envoyées.")
        self.assertEqual((p.evaluate(moving), p.locator(".sent path").evaluate("e => getComputedStyle(e).strokeDashoffset")), (0, "0px"))

    def test_the_page_is_one_file_without_any_outside_address(self):
        html = PAGE.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"""(?:src|href)=["'](?!data:)[^"']+|url\((?!data:)[^)]*\)""", html), [])
        self.assertEqual([u for u in re.findall(r"https?://[\w./-]+", html) if "w3.org" not in u], [])
        self.assertNotRegex(html, r"localStorage|sessionStorage|indexedDB|console\.|serviceWorker|sendBeacon")


if __name__ == "__main__":
    unittest.main()
