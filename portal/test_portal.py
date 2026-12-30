"""Browser tests for the demo portal (real browser, no mocks). Run from the project root:

    python -m portal.test_portal            # uses Microsoft Edge (installed on Windows), else Chrome
    PORTAL_BROWSER=/usr/bin/google-chrome python -m portal.test_portal     # any Chromium path

Needs: pip install playwright   (no browser download: it drives the browser you already have).
"""
import functools
import http.server
import io
import json
import os
import re
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
KB_IDS = sorted(p["id"] for p in json.loads((HERE.parent / "kb" / "programs.json").read_text(encoding="utf-8"))["programs"])      # le portail a un formulaire par fiche
TODAY = "2026-12-16"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def make_docx():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
    return b.getvalue()


STEP1 = dict(nom="BENNANI", prenom="YOUSSEF", cin="AB123456", date_naissance="02/05/1994", sexe="M",
             adresse="12 RUE ATLAS, AGDAL, RABAT", ville_residence="Rabat", telephone="0600000000", email="youssef.test@example.com")
STEP2 = dict(statut="creation", raison_sociale_prevue="Savonnerie Argan Test SARL", forme_prevue="SARL",
             secteur="Agriculture et agroalimentaire", effectif="0")
STEP3 = dict(intitule="Atelier de savons artisanaux à base d'huile d'argan",
             description="Création d'un atelier de fabrication de savons et de cosmétiques naturels à base d'huile d'argan, vendus aux boutiques, aux hôtels et en ligne.",
             investissement="310000", montant="250000", apport="60000", duree="60", emplois="3", demarrage="01/03/2027",
             ville_projet="Salé", banque="Banque Atlas Démo")


class Server:
    def __enter__(self):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(HERE))
        handler.log_message = lambda *a, **k: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/index.html"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()


def launch(p):
    spec = os.environ.get("PORTAL_BROWSER", "")
    if spec.startswith("/") or spec.endswith(".exe"):
        return p.chromium.launch(executable_path=spec)
    for channel in ([spec] if spec else ["msedge", "chrome"]):
        try:
            return p.chromium.launch(channel=channel)
        except Exception:
            continue
    for path in ("/usr/bin/google-chrome", "/usr/bin/chromium"):
        if os.path.exists(path):
            return p.chromium.launch(executable_path=path)
    raise RuntimeError("No Chromium-based browser found: set PORTAL_BROWSER")


def put(page, fid, val):
    box = page.locator(f'[data-field="{fid}"]')
    box.wait_for()
    if box.locator("select").count():
        box.locator("select").select_option(val)
    elif box.locator('input[type="radio"]').count():
        box.locator(f'input[value="{val}"]').check()
    elif box.locator("textarea").count():
        box.locator("textarea").fill(val)
    else:
        box.locator("input").fill(val)


def fill(page, data):
    for k, v in data.items():
        put(page, k, v)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server().__enter__()
        cls.pw = sync_playwright().start()
        cls.browser = launch(cls.pw)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.files = {}
        for name, data in (("Plan_affaires.pdf", PDF), ("Plan_affaires.docx", make_docx()), ("Plan avec espace.pdf", PDF), ("notes.txt", b"hello"),
                           ("faux.pdf", b"not a pdf at all"), ("vide.pdf", b""), ("gros.pdf", PDF + b"0" * (5 * 1024 * 1024 + 10))):
            p = Path(cls.tmp.name) / name
            p.write_bytes(data)
            cls.files[name] = str(p)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.srv.__exit__()
        cls.tmp.cleanup()

    def setUp(self):
        self.ctx = self.browser.new_context(locale="fr-FR")
        self.page = self.ctx.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("dialog", lambda d: (self.errors.append("dialog: " + d.message), d.dismiss()))

    def tearDown(self):
        self.ctx.close()
        self.assertEqual(self.errors, [], "JavaScript errors or dialogs in the page")

    def open(self, qs=""):
        self.page.goto(f"{self.srv.url}?today={TODAY}&{qs}")

    def choose(self, prog="intelaka"):
        self.page.check(f"#prog-{prog}")
        self.page.click("button[type=submit]")

    def next(self):
        self.page.click("button[type=submit]")

    def attach(self, slot, path):
        """Joint une pièce et attend que le portail l'ait lue : « Continuer » avant cela signale à raison une pièce manquante."""
        self.page.set_input_files(slot, path)
        self.page.wait_for_function("(s) => document.querySelector(s).textContent.includes('Reçu')", arg=slot.replace("#doc-", "#st-"))

    def to_step(self, n, qs="captcha=off", prog="intelaka"):
        self.open(qs)
        self.choose(prog)
        for i, data in enumerate((STEP1, STEP2, STEP3), 1):
            if i == n:
                return
            fill(self.page, data)
            self.next()
            self.page.wait_for_selector("h1")

    def to_documents(self, qs="captcha=off", prog="intelaka"):
        self.open(qs)
        self.choose(prog)
        for data in (STEP1, STEP2, STEP3):
            fill(self.page, data)
            self.next()
        self.page.check("#attest")
        self.page.check("#cond")
        self.page.check("#robot")
        self.next()
        self.page.wait_for_selector("input[type=file]")

    def err_text(self):
        return self.page.locator("#summary, .error").all_inner_texts()


class TestFlow(Base):
    def test_full_submission_program_a(self):
        self.to_documents()
        for slot in ("cin_copy", "cv_promoters", "business_plan", "financing_plan", "financial_forecasts"):
            self.attach(f"#doc-{slot}", self.files["Plan_affaires.pdf" if slot != "cv_promoters" else "Plan_affaires.docx"])
        self.next()
        self.page.wait_for_selector("#submit")
        self.page.click("#submit")
        self.page.wait_for_selector("#reference")
        ref = self.page.inner_text("#reference")
        self.assertRegex(ref, r"^DEMO-2026-[0-9A-F]{8}$")
        body = self.page.inner_text("main")
        self.assertIn("BENNANI", body)
        self.assertIn("250 000 MAD".replace(" ", " "), body.replace(" ", " "))
        rec = self.page.evaluate("window.guichetDemo.lastReceipt()")
        self.assertTrue(rec["demo"])
        self.assertEqual(len(rec["files"]), 5)

    def test_same_data_gives_same_reference(self):
        refs = []
        for _ in range(2):
            self.setUp()
            self.to_documents()
            for slot in ("cin_copy", "cv_promoters", "business_plan", "financing_plan", "financial_forecasts"):
                self.attach(f"#doc-{slot}", self.files["Plan_affaires.pdf"])
            self.next()
            self.page.click("#submit")
            self.page.wait_for_selector("#reference")
            refs.append(self.page.inner_text("#reference"))
            self.tearDown()
        self.assertEqual(refs[0], refs[1])

    def test_program_b_needs_the_bank_letter(self):
        self.open("captcha=off")
        self.choose("damane_express")
        s3 = dict(STEP3, banque_accord=STEP3["banque"])
        s3.pop("banque")
        for data in (STEP1, STEP2, s3):
            fill(self.page, data)
            self.next()
        self.page.check("#attest")
        self.page.check("#cond")
        self.page.check("#robot")
        self.next()
        for slot in ("cin_copy", "cv_promoters", "business_plan", "financing_plan", "financial_forecasts"):
            self.attach(f"#doc-{slot}", self.files["Plan_affaires.pdf"])
        self.next()
        self.assertTrue(any("accord de principe" in t for t in self.err_text()))
        self.attach("#doc-bank_letter", self.files["Plan_affaires.pdf"])
        self.next()
        self.page.wait_for_selector("#submit")

    def test_reload_keeps_the_draft(self):
        self.to_step(2)
        self.page.reload()
        self.page.wait_for_selector("h1")
        self.assertIn("Entreprise", self.page.inner_text("h1"))
        self.page.goto(self.page.url.split("#")[0] + "#/etape/1")
        self.assertEqual(self.page.locator('[data-field="nom"] input').input_value(), "BENNANI")


# one realistic step-3 per programme (amounts respect each ceiling), keyed by knowledge-base id
def step3_for(pid):
    d = dict(STEP3)
    d.pop("banque")
    extra = {
        "intelaka": dict(duree="60", banque="Banque Atlas Démo"),
        "damane_express": dict(duree="60", banque_accord="Banque Atlas Démo"),
        "ilayki_invest": dict(duree="60", banque="Banque Atlas Démo"),
        "indh_entrepreneurship": dict(investissement="120000", montant="90000", apport="30000", structure="Commune de Salé Démo"),
        "tech_start": dict(investissement="300000", montant="190000", apport="110000", structure="Incubateur Atlas Démo"),
        "charte_tpme": dict(structure="Centre régional d'investissement Rabat Démo"),
        "tech_boost": dict(duree="60", structure="Opérateur Innov Démo"),
        "mdm_invest": dict(mre_pays="France", mre_carte="123456789", investissement="350000", apport="100000"),
        "pact_maroc_pme": dict(type_pact="Qualité"),
        "capaccess": dict(duree="60", banque="Banque Atlas Démo", ratio_dette="2.8"),
        "start_tpe": dict(investissement="300000", montant="50000", apport="250000", duree="48", banque="Banque Atlas Démo", credit_bancaire="200000"),
        "green_invest": dict(duree="60", banque="Banque Atlas Démo", type_vert="Énergie solaire", apport="100000", investissement="350000"),
        "istitmar_tpe": dict(nature_invest="Investissement matériel"),
        "istitmar_pme": dict(nature_invest="Investissement matériel et immatériel", investissement="350000", montant="250000", apport="100000"),
        "tahfiz_anapec": dict(nb_recrutements="3", salaire_brut="4000", type_contrat="CDI", structure="Agence locale de l'emploi Rabat Démo"),
    }[pid]
    d.update(extra)
    if "duree" not in extra:
        d.pop("duree", None)
    if pid == "tahfiz_anapec":
        for k in ("investissement", "montant", "apport", "emplois"):
            d.pop(k, None)
    if pid == "green_invest":
        d["montant"] = "250000"
    return d


class TestAllProgrammes(Base):
    def run_programme(self, pid, qs="captcha=off"):
        self.open(qs)
        self.choose(pid)
        for data in (STEP1, STEP2, step3_for(pid)):
            fill(self.page, data)
            self.next()
            self.page.wait_for_selector("h1")
        self.page.check("#attest")
        self.page.check("#cond")
        self.page.check("#robot")
        self.next()
        self.page.wait_for_selector("input[type=file]")
        slots = self.page.evaluate("GD.slotsFor(%r, window.guichetDemo.state().data)" % pid)
        for s in slots:
            if s["required"]:
                self.attach(f"#doc-{s['id']}", self.files["Plan_affaires.pdf"])
        self.next()
        self.page.wait_for_selector("#submit")
        self.page.click("#submit")
        self.page.wait_for_selector("#reference")
        return self.page.evaluate("window.guichetDemo.lastReceipt()")

    def test_every_programme_can_be_submitted(self):
        ids = self.browser_ids()
        self.tearDown()
        self.assertEqual(sorted(ids), KB_IDS)
        for pid in ids:
            self.setUp()
            rec = self.run_programme(pid)
            self.assertRegex(rec["reference"], r"^DEMO-2026-[0-9A-F]{8}$", pid)
            self.assertEqual(rec["programme"], pid)
            self.tearDown()

    def browser_ids(self):
        self.open()
        return self.page.evaluate("GD.PROGRAMS.map(p => p.id)")

    def test_programme_page_lists_every_programme(self):
        self.open("captcha=off")
        self.page.wait_for_selector("input[name=programme]")
        self.assertEqual(self.page.locator("input[name=programme]").count(), len(KB_IDS))
        self.assertEqual(self.page.locator("input[name=programme]:disabled").count(), 0)

    def test_each_programme_has_its_own_ceiling(self):
        self.open("captcha=off")
        got = self.page.evaluate("Object.fromEntries(GD.PROGRAMS.map(p => [p.id, p.max]))")
        self.assertEqual(got["indh_entrepreneurship"], 100000)
        self.assertEqual(got["start_tpe"], 50000)
        self.assertEqual(got["capaccess"], 30000000)

    def to_step3(self, pid):
        self.open("captcha=off")
        self.choose(pid)
        for data in (STEP1, STEP2):
            fill(self.page, data)
            self.next()
            self.page.wait_for_selector("h1")

    def test_small_programme_ceiling_blocks_the_sample_amount(self):
        self.to_step3("indh_entrepreneurship")
        fill(self.page, dict(step3_for("indh_entrepreneurship"), investissement="350000", montant="250000", apport="100000"))
        self.next()
        self.assertTrue(any("plafond" in t for t in self.err_text()))

    def test_start_tpe_bank_credit_cap(self):
        self.to_step3("start_tpe")
        fill(self.page, dict(step3_for("start_tpe"), credit_bancaire="400000"))
        self.next()
        self.assertTrue(any("300000" in t for t in self.err_text()))

    def test_capaccess_ratio_needs_a_decimal_point(self):
        self.to_step3("capaccess")
        fill(self.page, dict(step3_for("capaccess"), ratio_dette="2,8"))
        self.next()
        self.assertTrue(any("point décimal" in t for t in self.err_text()))

    def test_own_funds_minimum_for_mdm_invest(self):
        self.to_step3("mdm_invest")
        fill(self.page, dict(step3_for("mdm_invest"), investissement="350000", montant="300000", apport="50000"))
        self.next()
        self.assertTrue(any("au moins 20" in t for t in self.err_text()))

    def own_funds_refused(self, pid, montant, apport, pct):
        self.to_step3(pid)
        fill(self.page, dict(step3_for(pid), investissement="350000", montant=montant, apport=apport))
        self.next()
        self.assertTrue(any(f"au moins {pct} %" in t for t in self.err_text()))

    def test_own_funds_minimum_for_istitmar_tpe(self):
        self.own_funds_refused("istitmar_tpe", "330000", "20000", 10)

    def test_own_funds_minimum_for_istitmar_pme(self):
        self.own_funds_refused("istitmar_pme", "300000", "50000", 20)

    def test_hiring_incentive_has_no_financing_plan(self):
        self.to_step3("tahfiz_anapec")
        for f in ("investissement", "montant", "apport", "duree"):
            self.assertEqual(self.page.locator(f'[data-field="{f}"]').count(), 0, f)
        self.assertEqual(self.page.locator('[data-field="nb_recrutements"]').count(), 1)

    def test_switching_programme_clears_files_and_changes_fields(self):
        self.to_step3("intelaka")
        self.assertEqual(self.page.locator('[data-field="banque"]').count(), 1)
        self.page.goto(self.page.url.split("#")[0] + "#/programme")
        self.choose("pact_maroc_pme")
        for _ in (1, 2):                      # the answers of steps 1 and 2 are kept: just confirm them
            self.next()
            self.page.wait_for_selector("h1")
        self.assertEqual(self.page.locator('[data-field="banque"]').count(), 0)
        self.assertEqual(self.page.locator('[data-field="type_pact"]').count(), 1)


class TestTraps(Base):
    def test_phone_with_spaces(self):
        self.to_step(1)
        fill(self.page, dict(STEP1, telephone="06 00 00 00 00"))
        self.next()
        self.assertTrue(any("sans espace" in t for t in self.err_text()))

    def test_date_format(self):
        self.to_step(1)
        fill(self.page, dict(STEP1, date_naissance="1994-05-02"))
        self.next()
        self.assertTrue(any("JJ/MM/AAAA" in t for t in self.err_text()))

    def test_cin_lowercase(self):
        self.to_step(1)
        fill(self.page, dict(STEP1, cin="ab123456"))
        self.next()
        self.assertTrue(any("CIN invalide" in t for t in self.err_text()))

    def test_conditional_fields_depend_on_status(self):
        self.to_step(2)
        self.assertEqual(self.page.locator('[data-field="rc"]').count(), 0)
        put(self.page, "statut", "sarl")
        for f in ("raison_sociale", "rc", "tribunal_rc", "ice", "date_creation"):
            self.assertEqual(self.page.locator(f'[data-field="{f}"]').count(), 1, f)
        put(self.page, "statut", "ae")
        self.assertEqual(self.page.locator('[data-field="numero_ae"]').count(), 1)
        self.assertEqual(self.page.locator('[data-field="ice"]').count(), 0)

    def test_amounts_must_be_plain_digits(self):
        self.to_step(3)
        fill(self.page, dict(STEP3, montant="250 000"))
        self.next()
        self.assertTrue(any("chiffres uniquement" in t for t in self.err_text()))

    def test_financing_plan_must_balance(self):
        self.to_step(3)
        fill(self.page, dict(STEP3, apport="50000"))
        self.next()
        self.assertTrue(any("équilibré" in t for t in self.err_text()))

    def test_program_ceiling(self):
        self.to_step(3)
        fill(self.page, dict(STEP3, investissement="1500000", montant="1300000", apport="200000"))
        self.next()
        self.assertTrue(any("plafond" in t for t in self.err_text()))

    def test_description_length(self):
        self.to_step(3)
        fill(self.page, dict(STEP3, description="x" * 1600))
        self.next()
        self.assertTrue(any("1500" in t for t in self.err_text()))

    def test_start_date_must_be_future(self):
        self.to_step(3)
        fill(self.page, dict(STEP3, demarrage="01/01/2026"))
        self.next()
        self.assertTrue(any("futur" in t for t in self.err_text()))

    def test_cannot_skip_steps(self):
        self.open("captcha=off")
        self.choose()
        self.page.goto(self.page.url.split("#")[0] + "#/documents")
        self.page.wait_for_selector("h1")
        self.assertIn("Identité", self.page.inner_text("h1"))

    def test_upload_rules(self):
        self.to_documents()
        up = lambda name, slot="business_plan": (self.page.set_input_files(f"#doc-{slot}", self.files[name]), self.page.wait_for_timeout(250), self.page.inner_text(f"#st-{slot}"))[2]
        self.assertIn("Nom de fichier invalide", up("Plan avec espace.pdf"))
        self.assertIn("Format refusé", up("notes.txt"))
        self.assertIn("pas un PDF valide", up("faux.pdf"))
        self.assertIn("vide", up("vide.pdf"))
        self.assertIn("trop volumineux", up("gros.pdf"))
        self.assertIn("Reçu", up("Plan_affaires.pdf"))
        self.assertIn("Reçu", up("Plan_affaires.docx", "cv_promoters"))

    def test_pdf_only_mode(self):
        self.to_documents("captcha=off&pdf_only=1")
        self.page.set_input_files("#doc-business_plan", self.files["Plan_affaires.docx"])
        self.page.wait_for_timeout(250)
        self.assertIn("PDF uniquement", self.page.inner_text("#st-business_plan"))

    def test_missing_required_documents_block(self):
        self.to_documents()
        self.next()
        self.assertTrue(any("Pièce manquante" in t for t in self.err_text()))

    def test_robot_check_needs_the_code(self):
        self.to_step(3, qs="")
        fill(self.page, STEP3)
        self.next()
        self.page.check("#attest")
        self.page.check("#cond")
        self.next()
        self.assertTrue(any("robot" in t for t in self.err_text()))
        self.page.click("#robot")
        self.page.wait_for_selector("canvas")
        self.page.fill("#robot-code", "WRONG")
        self.page.click(".challenge button")
        self.assertTrue(any("incorrect" in t for t in self.err_text()))

    def test_there_is_no_login_and_no_secret_field(self):
        self.open("captcha=off")
        for where in ("", "#/login", "#/connexion"):            # une ancienne adresse mène au choix du programme
            self.page.goto(self.page.url.split("#")[0] + where)
            self.page.wait_for_selector("input[name=programme]")
        self.assertIn("Choisissez un programme", self.page.inner_text("h1"))
        source = "".join((HERE / f).read_text(encoding="utf-8") for f in ("app.js", "fields.js", "index.html"))
        for word in ("type: 'password'", 'type="password"', "login-", "DEMO_CODE", "Mot de passe", "Code d\\'accès"):
            self.assertNotIn(word, source)

    def test_the_email_is_only_a_contact_field(self):
        self.open("captcha=off")
        self.assertEqual(self.page.locator("input[type=email]").count(), 0)
        self.choose()
        self.page.wait_for_selector('[data-field="email"]')
        self.assertEqual(self.page.locator('[data-field="email"] input').get_attribute("autocomplete"), "email")


class TestVariants(Base):
    def test_every_variant_still_completes(self):
        seen_labels = set()
        for v in range(0, 13):
            self.setUp()
            self.to_documents(f"captcha=off&variant={v}")
            seen_labels.add(self.page.evaluate("GD.labelFor('nom', %d)" % v))
            for slot in ("cin_copy", "cv_promoters", "business_plan", "financing_plan", "financial_forecasts"):
                self.attach(f"#doc-{slot}", self.files["Plan_affaires.pdf"])
            self.next()
            self.page.click("#submit")
            self.page.wait_for_selector("#reference")
            self.assertRegex(self.page.inner_text("#reference"), r"^DEMO-2026-[0-9A-F]{8}$", f"variant {v}")
            self.tearDown()
        self.assertGreater(len(seen_labels), 1, "labels never change between variants")

    def test_variants_change_labels_and_order(self):
        orders = set()
        for v in (0, 1, 2, 3, 5):
            self.setUp()
            self.to_step(1, f"captcha=off&variant={v}")
            orders.add(tuple(self.page.locator("[data-field]").evaluate_all("els=>els.map(e=>e.dataset.field)")))
            self.tearDown()
        self.assertGreater(len(orders), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)