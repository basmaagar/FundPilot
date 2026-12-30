"""Le parcours complet dans un vrai navigateur (sans fenêtre), sur l'interface React construite : programme -> identité -> dossier -> pièces ->
agent de dépôt -> récépissé, avec une identité synthétique et le portail de démonstration servi en local (?captcha=off).
Les moteurs d'image (OCR, visage, pose) sont remplacés : aucune photo réelle. Tout le reste est l'application telle quelle.
Avant :  cd web ; npm install ; npm run build        Lancer :  python -m unittest api.test_e2e
Captures d'écran :  FUNDPILOT_E2E_SHOTS=<dossier>"""
import functools
import http.server
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from services import test_services as T                     # d'abord : il neutralise les clés et n8n

import uvicorn
from playwright.sync_api import expect, sync_playwright

from api import app as web
from delivery import Delivery
from dossier import fields as dfields
from dossier import sample
from services import identity, runtime
from submitter.browser import launch

ROOT = Path(__file__).resolve().parent.parent
SHOTS = os.environ.get("FUNDPILOT_E2E_SHOTS")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def as_typed(value):
    """Une réponse de la fiche, comme une personne la taperait."""
    return "\n".join(f"{i['label']} : {i['amount_mad']}" for i in value) if isinstance(value, list) else str(value)


@unittest.skipUnless((ROOT / "web" / "dist" / "index.html").exists(), "interface non construite (cd web ; npm run build)")
class TestJourney(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        from storage.handoff import Handoff
        from storage.local import LocalStore
        from storage.vault import Vault
        handoff = Handoff(Vault(LocalStore(self.tmp.name + "/v"), 1800, self.tmp.name + "/audit.jsonl"), port=0, public_host="127.0.0.1", secret_path=self.tmp.name + "/k")
        dlv, card = Delivery(out_dir=self.tmp.name + "/d"), T.np.full((540, 856, 3), 190, T.np.uint8)
        f = lambda v: {"value": v, "conf": .95, "source": "box"}
        read = ({"front": card, "back": card}, {k: {"ok": True, "problems": []} for k in ("front", "back")},
                {"front": {"fields": {k: f(v) for k, v in sample.SAMPLE_IDENTITY["data"].items()}, "flags": []}, "back": {"fields": {}, "flags": [], "mrz": None}}, "")
        for p in (mock.patch.object(runtime, "get_delivery", lambda: dlv), mock.patch.object(identity, "get_handoff", lambda: handoff),
                  mock.patch.object(identity, "read_card", return_value=read),
                  mock.patch.object(identity, "compare_face", return_value=({"match": True, "score": .61, "threshold": .36, "backend": "test"}, "")),
                  mock.patch.object(identity, "check_pose", return_value=(True, .31, .02)),
                  mock.patch.dict(os.environ, {"FUNDPILOT_HEADLESS": "1", "FUNDPILOT_CV_PDF": "0", "FUNDPILOT_HISTORY": self.tmp.name + "/h.jsonl",
                                               "FUNDPILOT_TRACKER": self.tmp.name + "/suivi.json", "FUNDPILOT_SNIPPETS": self.tmp.name + "/textes.json"})):
            p.start()
            self.addCleanup(p.stop)
        self.jpg = identity.encode(card)

        portal = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "portal")))
        threading.Thread(target=portal.serve_forever, daemon=True).start()
        self.addCleanup(portal.shutdown)
        self.portal = f"http://127.0.0.1:{portal.server_address[1]}/index.html?captcha=off"

        server = uvicorn.Server(uvicorn.Config(web.app, host="127.0.0.1", port=0, access_log=False, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.05)
        self.base = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"

        def stop():                                        # ferme aussi les agents et efface les sessions
            server.should_exit = True
            thread.join(20)
        self.addCleanup(stop)

        self.pw = sync_playwright().start()
        self.addCleanup(self.pw.stop)
        browser = launch(self.pw)
        self.addCleanup(browser.close)
        self.page = browser.new_context(base_url=self.base, viewport={"width": 1280, "height": 900}).new_page()
        self.page.set_default_timeout(15000)
        self.problems, self.outside = [], []
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))
        self.page.on("console", lambda m: self.problems.append(m.text) if m.type == "error" else None)
        self.page.on("request", lambda r: None if r.url.startswith((self.base, "data:", "blob:")) else self.outside.append(r.url))

    def shot(self, name):
        if SHOTS:
            self.page.wait_for_timeout(600)                # fin du fondu
            self.page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)

    def click(self, name, **kw):
        self.page.get_by_role("button", name=name, exact=True, **kw).click()

    def to_the_dossier(self, status=True):
        """I à III : programme, verdict, identité vérifiée ; puis le profil complété à l'étape IV."""
        p = self.page
        p.goto("/")
        self.shot("1-accueil")
        self.click("Choisir un programme")

        # I et II. programme et verdict
        p.get_by_role("button", name=re.compile("^(Choisir ce programme|Programme choisi) : Damane Intelak")).click()
        self.shot("2-choix")
        self.click("Continuer vers la piste")
        expect(p.locator(".arrivee")).to_contain_text("Damane Intelak")
        for label, value in (("Statut juridique", "sarl"), ("Secteur", "agri_food")):
            if p.get_by_label(label, exact=True).count():
                p.get_by_label(label, exact=True).select_option(value)
        for label, value in ((r"^Âge de l'entreprise", "0"), (r"^Chiffre d'affaires annuel", "0"), (r"^Montant à emprunter", "250000"), (r"^Âge$", "31")):
            field = p.get_by_label(re.compile(label))
            if field.count():
                field.fill(value)
        self.shot("2-programme")
        self.click("Continuer : vérifier mon identité")

        # III. identité
        expect(p.get_by_role("heading", level=1)).to_have_text("Vérifier votre identité")
        consent = p.get_by_label(re.compile("^J'accepte que FundPilot"))
        consent.click()                                    # la case suit l'état confirmé par le serveur
        expect(consent).to_be_checked()
        p.get_by_role("tab", name="Téléverser des photos").click()
        photo = lambda n: {"name": n, "mimeType": "image/jpeg", "buffer": self.jpg}
        p.get_by_label(re.compile("Recto")).set_input_files(photo("recto.jpg"))
        p.get_by_label(re.compile("Verso")).set_input_files(photo("verso.jpg"))
        self.click("Lire la carte")
        expect(p.get_by_label("Nom", exact=True)).to_have_value("BENNANI")
        self.click("Confirmer les données")
        p.get_by_label(re.compile(": selfie")).set_input_files(photo("selfie.jpg"))
        for i in (1, 2):
            p.get_by_label(re.compile(f"photo de la pose {i}")).set_input_files(photo("pose.jpg"))
        expect(p.get_by_text("IDENTITÉ VÉRIFIÉE")).to_be_visible()
        self.shot("3-identite")
        self.click("Continuer : préparer mon dossier")

        expect(p.get_by_role("heading", level=1)).to_have_text("Préparer votre dossier")
        if not status:                                       # il sera demandé avant le départ de l'agent
            return
        p.get_by_text("Compléter mon profil", exact=True).click()
        p.get_by_label("Statut juridique", exact=True).select_option("sarl")
        self.click("Enregistrer mon profil")
        expect(p.get_by_text(re.compile("Statut juridique : "))).to_be_visible()
        expect(p.get_by_role("button", name="Construire le dossier", exact=True)).to_be_disabled()

    def fill_the_fiche(self):
        for key, spec in dfields.BY_KEY.items():
            field = self.page.get_by_label(spec["question"], exact=True)
            if field.count():
                field.fill(as_typed({**sample.SAMPLE_RECORD, "legal_form": "SARL"}[key]))
        self.shot("4-dossier-fiche")
        self.click("Enregistrer la fiche")

    def built(self):
        expect(self.page.get_by_text(re.compile(r"documents sur \d+ sont complets"))).to_be_visible(timeout=60000)

    def clean(self, refused=0):
        """Rien de sensible dans le navigateur, aucun appel extérieur, aucune erreur (sauf les refus 400 attendus)."""
        self.assertEqual(self.page.evaluate("[localStorage.length, sessionStorage.length, document.cookie]"), [0, 0, ""])
        self.assertEqual(self.outside, [])
        self.assertEqual(len([x for x in self.problems if "400" in x]), refused)
        self.assertEqual([x for x in self.problems if "400" not in x], [])

    def test_a_refresh_keeps_the_dossier_and_forgets_the_pieces(self):
        p = self.page
        self.to_the_dossier()
        self.fill_the_fiche()
        expect(p.get_by_text("Tout ce qu’il faut pour les documents choisis est renseigné.")).to_be_visible()
        cin = p.get_by_label(re.compile("^Choisir un fichier : .*CIN"))
        cin.set_input_files({"name": "cin.pdf", "mimeType": "application/pdf", "buffer": T.PNG})
        expect(p.get_by_text("Le contenu ne correspond pas à l'extension du fichier.").first).to_be_visible()
        cin.set_input_files({"name": "cin.pdf", "mimeType": "application/pdf", "buffer": T.PDF})
        expect(p.get_by_text("Jointe : cin.pdf")).to_be_visible()
        self.click("Construire le dossier")
        self.built()
        with p.expect_download() as got:
            p.get_by_role("link", name=re.compile(r"^Rapport.*\.docx$")).click()
        self.assertTrue(Path(got.value.path()).read_bytes().startswith(b"PK"))
        self.shot("5-dossier-construit")
        p.reload()                                          # F5 garde le dossier construit et oublie les pièces
        expect(p.get_by_text(re.compile(r"documents sur \d+ sont complets"))).to_be_visible()
        expect(p.get_by_text("Jointe : cin.pdf")).to_have_count(0)
        self.clean(refused=1)                                # le faux PDF

    def test_from_the_programme_to_the_receipt(self):
        p = self.page
        self.to_the_dossier(status=False)
        self.fill_the_fiche()
        expect(p.get_by_text("Tout ce qu’il faut pour les documents choisis est renseigné.")).to_be_visible()
        must = p.locator(".pieces .card").filter(has=p.get_by_text(re.compile("^obligatoire"))).filter(has=p.locator("input[type=file]"))
        for left in range(must.count(), 0, -1):            # chaque pièce jointe sort de la liste
            must.first.locator("input[type=file]").set_input_files({"name": "piece.pdf", "mimeType": "application/pdf", "buffer": T.PDF})
            expect(must).to_have_count(left - 1)
        p.get_by_label(re.compile("^Choisir un fichier : .*CIN")).set_input_files({"name": "cin.pdf", "mimeType": "application/pdf", "buffer": T.PDF})
        expect(p.get_by_text("Jointe : cin.pdf")).to_be_visible()
        self.click("Construire le dossier")
        self.built()
        self.click("Continuer : envoi")

        # V. l'agent : tout est demandé avant, il s'arrête s'il manque l'accord, puis dépose après approbation
        p.get_by_label("Adresse du portail").fill(self.portal)
        p.get_by_label("Quelle banque partenaire choisissez-vous ?").select_option("Caisse du Rif Démo")
        effectif = p.get_by_label(re.compile("^Nombre de salariés"))
        if effectif.count():
            effectif.fill("0")
        status = p.get_by_label("Quel est le statut juridique de l'entreprise ?")
        self.assertEqual(status.input_value(), "")           # aucun statut choisi d'avance
        status.select_option("Société en cours de création")
        self.shot("6-envoi")
        self.click("Lancer l’agent")
        expect(p.get_by_text("L’agent s’est arrêté AVANT l’envoi")).to_be_visible(timeout=90000)
        self.shot("7-manque")
        consent = p.get_by_label(re.compile("^J’autorise l’agent"))
        expect(consent).to_be_visible(timeout=90000)
        consent.check()
        self.click("Compléter et relancer")
        approve = p.get_by_role("button", name="Approuver et soumettre")
        expect(approve).to_be_visible(timeout=90000)
        self.shot("8-approbation")
        approve.click()
        expect(p.get_by_text("Soumis. Référence du récépissé")).to_be_visible(timeout=60000)
        expect(p.get_by_text("(vérifiée par rapport à vos données)")).to_be_visible()
        self.shot("9-recepisse")
        p.get_by_role("link", name="Suivi").click()          # le suivi a noté l'envoi et le récépissé tout seul
        expect(p.get_by_text("Récépissé reçu", exact=True)).to_be_visible()
        expect(p.get_by_text(re.compile(r"Récépissé DEMO-\d{4}-[0-9A-F]{8}"))).to_be_visible()
        self.clean()

    def test_the_tracker_from_the_dossier_to_the_answer(self):
        """Dossier construit, marqué envoyé, récépissé noté, réponse saisie ; un texte validé est repris au passage."""
        p = self.page
        self.to_the_dossier()
        self.fill_the_fiche()
        p.get_by_text("Textes réutilisables", exact=True).click()
        self.click("Enregistrer pour réutiliser : Description du projet")
        expect(p.get_by_text(re.compile("^Enregistré le "))).to_be_visible()
        self.shot("t1-textes")
        p.get_by_label("Ajouter un programme").select_option("damane_express")
        p.get_by_text(re.compile("^Damane Express : ")).click()
        again = p.get_by_label(dfields.BY_KEY["project_summary"]["question"], exact=True)
        expect(again).to_have_value(sample.SAMPLE_RECORD["project_summary"])
        expect(p.get_by_text("Repris d’un texte validé : vous pouvez encore le modifier.").first).to_be_visible()
        self.click("Retirer Damane Express")
        expect(again).to_have_count(0)
        self.click("Construire le dossier")
        self.built()

        p.get_by_role("link", name="Suivi").click()
        card = p.get_by_role("region", name=re.compile("^Damane Intelak"))
        expect(card.get_by_text("Dossier prêt", exact=True)).to_be_visible()
        self.shot("t2-suivi")
        card.get_by_label("Date d’envoi").fill("2026-01-05")
        card.get_by_role("button", name="Marquer comme envoyé").click()
        expect(card.get_by_text("Envoyé", exact=True)).to_be_visible()
        expect(card.get_by_text("Attente trop longue", exact=True)).to_be_visible()
        self.shot("t3-retard")
        card.get_by_text("Modifier", exact=True).click()
        card.get_by_label("Numéro de récépissé").fill("REC-2026-0042")
        card.get_by_role("button", name="Enregistrer le récépissé").click()
        expect(card.get_by_text("Récépissé reçu", exact=True)).to_be_visible()
        p.reload()                                           # le suivi, lui, survit à F5
        expect(card.get_by_text(re.compile("Récépissé REC-2026-0042"))).to_be_visible()
        card.get_by_label("Réponse de l’organisme").select_option("Acceptée")
        expect(card.get_by_text("Réponse reçue : acceptée")).to_be_visible()
        expect(card.get_by_text("Attente trop longue", exact=True)).to_have_count(0)
        self.shot("t4-reponse")
        self.clean()

    def test_the_goal_path_on_a_small_screen_with_the_keyboard(self):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 800})
        p.goto("/objectif")
        p.get_by_role("button", name=re.compile("^S'équiper|équip", re.I)).first.press("Enter")
        p.get_by_role("button", name="Société (SARL)").press("Enter")
        for label, value in (("Coût total", "2 000 000"), ("Part que vous", "400 000"), ("Il y a combien", "2"), ("Chiffre d’affaires", "1500000")):
            p.get_by_label(re.compile("^" + label)).fill(value)
        self.shot("m1-chiffres")
        p.keyboard.press("Enter")
        p.get_by_role("button", name=re.compile("^Montant le plus élevé")).click()
        expect(p.get_by_text("Programmes encore possibles")).to_be_visible()
        self.click("Voir mes pistes maintenant")
        expect(p.get_by_role("heading", level=1)).to_have_text("Vos pistes de financement")
        p.get_by_role("tab", name="Pourquoi").press("ArrowRight")
        expect(p.get_by_role("tab", name="Documents")).to_be_focused()
        self.shot("m2-pistes")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        self.click("Continuer : vérifier mon identité")
        expect(p.get_by_text("Programme retenu :")).to_be_visible()
        self.assertEqual(self.problems, [])


if __name__ == "__main__":
    unittest.main()
