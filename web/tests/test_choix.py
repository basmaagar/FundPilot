"""Les deux entrées de l'écran Choix, la piste d'un programme choisi et les poses guidées par l'anneau, dans un vrai navigateur à 390 et 1280 px ;
et les tris de l'interface (web/src/choix.ts, web/src/visage.ts), comparés à kb/financement.py. Aucune vraie photo.
Avant :  cd web ; npm run build:e2e        Lancer, depuis la racine :  python -m web.tests.parcours web.tests.test_choix"""
import itertools
import json
import math
import re
import shutil
import subprocess
import unittest
from unittest import mock

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from dossier import sample
from kb import financement as fin
from services import identity
from services.texts import PROGS, pname
from web.tests import mesures, test_medina                 # les modules, pas les classes : leurs tests ne doivent pas tourner deux fois

SRC = E.ROOT / "web" / "src"
ENTREES = ("Je connais mon programme", "Je pars de mon objectif")
SECTEURS = {"left": range(30, 42), "right": range(6, 18), "up": [*range(42, 48), *range(6)], "down": range(18, 30)}
CONSIGNES = {"left": "Tournez lentement la tête vers la gauche", "right": "Tournez lentement la tête vers la droite", "up": "Levez un peu le menton", "down": "Baissez un peu le menton"}
CALMES = "() => Promise.all(document.getAnimations().filter((a) => a.effect.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => 0))).then(() => 0)"


def ordre(besoin="", duree=""):
    """L'ordre attendu, calculé par le moteur : le besoin, puis la durée, puis l'ordre de la base."""
    rang = lambda p: (not (besoin and fin.answers({"types": fin.types_of(p)}, besoin)), fin.duration_rank(fin.duration_of(p), duree or None))
    return [p["id"] for p in sorted(PROGS.values(), key=rang)]


@unittest.skipUnless(shutil.which("node"), "node absent")
class TestTris(unittest.TestCase):
    """Le TypeScript, exécuté par Node, contre le Python qui fait foi."""

    def node(self, module, code, data=None):
        script = f"const m = await import({json.dumps((SRC / module).as_uri())}); const d = {json.dumps(data)}; console.log(JSON.stringify({code}))"
        out = subprocess.run(["node", "--experimental-strip-types", "--no-warnings", "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_les_mots_et_les_reperes_sont_ceux_du_moteur(self):
        got = self.node("choix.ts", "{ t: m.TYPES, b: m.BESOINS, d: m.DUREES }")
        self.assertEqual({k: tuple(v) for k, v in got["t"].items()}, fin.TYPES)
        self.assertEqual({k: (*v["mots"], tuple(v["types"])) for k, v in got["b"].items()}, fin.BESOINS)
        self.assertEqual({k: (v["de"], math.inf if v["a"] is None else v["a"], *v["mots"]) for k, v in got["d"].items()}, fin.DUREES)

    def test_le_classement_est_celui_du_moteur(self):
        progs = [{"id": p["id"], "types": fin.types_of(p), "duree": [p.get("duree_min_mois"), p.get("duree_max_mois")]} for p in PROGS.values()]
        cas = [list(c) for c in itertools.product(["", *fin.BESOINS], ["", *fin.DUREES])]
        got = self.node("choix.ts", "d.cas.map(([b, x]) => m.classer(d.progs, b, x).map((p) => p.id))", {"progs": progs, "cas": cas})
        self.assertEqual(got, [ordre(*c) for c in cas])
        bornes = [None, 1, 12, 13, 24, 60, 84, 85, 144]
        durees = [[a, b] for a in bornes for b in bornes if a is None or b is None or a <= b]
        got = self.node("choix.ts", "d.map((x) => [m.dureeEnMots(x, false), m.dureeEnMots(x, true), ...['court', 'moyen', 'long'].map((v) => m.rangDuree(x, v))])", durees)
        self.assertEqual(got, [[fin.duration_text(d), fin.duration_text(d, "en"), *(fin.duration_rank(d, v) for v in ("court", "moyen", "long"))] for d in durees])

    def test_l_anneau_et_la_maille(self):
        for cle, nom in identity.POSE.items():
            with self.subTest(cle):
                pose, traits = self.node("visage.ts", "[m.poseDe(d), m.anneau([], m.poseDe(d))]", nom)
                self.assertEqual(pose["texte"], CONSIGNES[cle])
                self.assertEqual({i for i, t in enumerate(traits) if t == "cours"}, set(SECTEURS[cle]))
                self.assertEqual(len(traits), 48)
        for lacet, tangage in ((0, 0), (-30, 0), (30, 0), (0, -16), (0, 16)):
            formes = self.node("visage.ts", "m.maille(...d)", [lacet, tangage])
            meridiens = [f["attributs"]["rx"] for f in formes if f["classe"] == "meridien"]
            for j, rx in enumerate(meridiens):
                self.assertAlmostEqual(rx, abs(34 * math.sin(math.radians(j * 30 + lacet))), delta=.051)
            self.assertEqual((len(meridiens), sum(f["classe"] == "parallele" for f in formes)), (6, 5))
        self.assertIn("vers ailleurs", self.node("visage.ts", "m.poseDe(d).texte", "ailleurs"))      # une pose inconnue reste lisible


@unittest.skipUnless((E.ROOT / "web" / "dist-e2e" / "index.html").exists(), "interface non construite (cd web ; npm run build:e2e)")
class TestChoix(unittest.TestCase):
    setUp, shot, click = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click"))
    fits = test_medina.TestMedina.fits

    def calme(self, where):
        """Rien ne déborde, cibles de 44 px, contrastes, et rien vers un autre site."""
        self.fits(where)
        self.page.evaluate(CALMES)
        self.assertEqual(self.page.evaluate(mesures.CONTRASTES, "main"), [], where)
        self.assertEqual((self.problems, self.outside), ([], []))

    def noms(self):
        return self.page.locator(".catalogue h3").all_text_contents()

    def test_je_connais_mon_programme_montre_tout_dans_l_ordre_de_la_base(self):
        p = self.page
        p.goto("/programme")
        expect(p.get_by_role("heading", name="Tous les programmes")).to_be_visible()
        expect(p.get_by_role("button", name=ENTREES[0])).to_have_attribute("aria-pressed", "true")
        expect(p.get_by_role("button", name=ENTREES[1])).to_have_attribute("aria-pressed", "false")
        self.assertEqual(self.noms(), [pname(i) for i in PROGS])
        expect(p.get_by_text("Correspond à votre besoin")).to_have_count(0)
        expect(p.get_by_role("group", name="Votre besoin")).to_have_count(0)
        filtres = p.get_by_role("group", name="Filtrer par type de financement").get_by_role("button")
        attendus = {fr: n for t, (fr, _) in fin.TYPES.items() if (n := sum(t in fin.types_of(x) for x in PROGS.values()))}
        self.assertEqual(filtres.count(), len(attendus) + 1)              # jamais de type sans programme
        for label, n in attendus.items():
            p.get_by_role("button", name=f"{label} ({n})", exact=True).click()
            expect(p.locator(".catalogue li")).to_have_count(n)
        filtres.first.click()
        expect(p.locator(".catalogue li")).to_have_count(len(PROGS))
        self.calme("/choix-programme")

    def test_je_pars_de_mon_objectif_trie_sans_rien_retirer(self):
        p, envois = self.page, []
        p.on("request", lambda r: envois.append(r.url) if r.method == "POST" else None)
        p.goto("/programme")
        aide = p.locator(".aide").inner_text()
        p.get_by_role("button", name=ENTREES[1]).click()
        expect(p.get_by_role("heading", name="Les pistes qui vous correspondent")).to_be_visible()
        self.assertNotEqual(p.locator(".aide").inner_text(), aide)
        self.assertEqual(self.noms(), [pname(i) for i in PROGS])          # rien de choisi : aucun tri, aucun badge
        expect(p.get_by_text("Correspond à votre besoin")).to_have_count(0)
        avant = len(envois)
        besoins, durees = p.get_by_role("group", name="Votre besoin"), p.get_by_role("group", name="Durée de crédit souhaitée")
        for (b, (mot, _, types)), (d, (_, _, visee, _)) in itertools.product(fin.BESOINS.items(), fin.DUREES.items()):
            besoins.get_by_role("button", name=mot, exact=True).click()
            durees.get_by_role("button", name=visee, exact=True).click()
            expect(besoins.locator("[aria-pressed=true]")).to_have_text(mot)
            self.assertEqual(self.noms(), [pname(i) for i in ordre(b, d)])
            expect(p.get_by_text("Correspond à votre besoin", exact=True)).to_have_count(sum(bool(set(types) & set(fin.types_of(x))) for x in PROGS.values()))
        self.assertEqual(len(envois), avant)                              # un tri de l'écran : rien n'est demandé au moteur de règles
        self.assertNotRegex(p.locator(".catalogue").inner_text(), "Admissible|Non admissible|À vérifier")
        self.calme("/choix-objectif")

    def test_les_entrees_au_clavier_a_390_px_et_les_envies_suivent_jusqu_a_la_piste(self):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 800})
        p.goto("/programme")
        p.get_by_role("button", name=ENTREES[1]).press("Enter")
        p.wait_for_url(re.compile("/objectif$"))
        p.get_by_role("button", name="Prêt d'honneur", exact=True).press("Space")
        p.get_by_role("button", name=re.compile("équip", re.I)).first.press("Enter")
        p.get_by_role("button", name="Société (SARL)").press("Enter")
        for label, value in (("Coût total", "2000000"), ("Part que vous", "400000"), ("Il y a combien", "2")):
            p.get_by_label(re.compile("^" + label)).fill(value)
        p.keyboard.press("Enter")
        expect(p.get_by_label("Besoin")).to_have_value("pret_honneur")    # dit une fois, au Choix
        p.get_by_role("button", name=re.compile("^Montant le plus élevé")).press("Enter")
        self.click("Voir mes pistes maintenant")
        banniere = p.locator(".arrivee")
        expect(banniere).to_contain_text("Vous arrivez de l’étape Choix")
        expect(banniere).to_contain_text(re.compile(r"objectif «\s.*équip.*\s»", re.I))
        expect(p.get_by_text("Où en êtes-vous ?")).to_be_visible()
        expect(p.locator(".steps [aria-current=step]")).to_contain_text("Piste")
        self.calme("/piste-objectif")
        self.click("EN")
        expect(banniere).to_contain_text("You come from the Choice step")

    def test_un_programme_choisi_mene_a_sa_piste(self):
        p, choisi = self.page, "damane_express"
        for depart, large in (("/programme", 1280), ("/objectif", 390)):
            with self.subTest(depart):
                p.set_viewport_size({"width": large, "height": 844})
                p.goto(depart)
                p.get_by_role("button", name=f"Choisir ce programme : {pname(choisi)}", exact=True).click()
                if depart == "/programme":
                    expect(p.get_by_role("button", name=f"Programme choisi : {pname(choisi)}", exact=True)).to_have_attribute("aria-pressed", "true")
                    self.click("Continuer vers la piste")
                p.wait_for_url(re.compile("/programme/piste$"))
                expect(p.locator(".arrivee")).to_contain_text(f"programme « {pname(choisi)} »")
                expect(p.locator(".steps [aria-current=step]")).to_contain_text("Piste")
                self.assertEqual(p.locator(".routes").count(), 0)         # ses questions seulement, aucune comparaison
                expect(p.get_by_role("heading", name=re.compile("^Verdict"))).to_be_visible()
                self.calme("/piste-programme")
                self.click("Changer de programme")
                expect(p.get_by_role("button", name=f"Programme choisi : {pname(choisi)}", exact=True)).to_be_visible()

    # ------------------------------------------------------------ identité : la carte et les poses
    def lire_la_carte(self):
        p = self.page
        p.goto("/identite")
        accord = p.get_by_label(re.compile("^J'accepte que FundPilot"))
        accord.click()
        expect(accord).to_be_checked()
        p.get_by_role("tab", name="Téléverser des photos").click()
        for face in ("Recto", "Verso"):
            p.get_by_label(re.compile(face)).set_input_files({"name": face + ".jpg", "mimeType": "image/jpeg", "buffer": self.jpg})
        self.click("Lire la carte")
        expect(p.locator(".scan-head")).to_contain_text("Carte lue · sur ce poste")

    def jusqu_aux_poses(self, poses):
        with mock.patch.object(identity.pose, "random_poses", return_value=list(poses)):
            self.lire_la_carte()
            self.click("Confirmer les données")
            self.page.get_by_label(re.compile(": selfie")).set_input_files({"name": "s.jpg", "mimeType": "image/jpeg", "buffer": self.jpg})
            expect(self.page.locator(".pose-n")).to_have_text(f"Pose 1 sur {len(poses)}")

    def pose(self, n):
        self.page.get_by_label(re.compile(f"photo de la pose {n}")).set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": self.jpg})

    def traits(self, etat):
        return set(self.page.eval_on_selector_all(".traits rect", "(l, e) => l.flatMap((x, i) => x.classList.contains(e) ? [i] : [])", etat))

    def test_la_carte_specimen_et_les_champs_masques(self):
        p, vraies = self.page, sample.SAMPLE_IDENTITY["data"]
        self.lu = json.loads(json.dumps(identity.read_card.return_value[2]))
        self.lu["front"]["fields"]["cin_number"]["conf"] = .4            # un champ douteux
        p.goto("/identite")
        expect(p.locator(".scan-head")).to_contain_text("En attente de la carte")
        with mock.patch.object(identity, "read_card", return_value=(*identity.read_card.return_value[:2], self.lu, "")):
            self.lire_la_carte()
        carte = p.locator(".specimen-card")
        for mot in ("spécimen", "EXEMPLE", "Prénom", "01.01.1990", "A 000000", "SPÉCIMEN"):
            expect(carte).to_contain_text(mot)
        self.assertEqual(carte.evaluate("e => [e.offsetWidth, e.offsetHeight]"), [250, 158])
        panneau = p.get_by_role("region", name="Lecture de la carte")
        for v in vraies.values():
            self.assertNotRegex(panneau.inner_text(), rf"\b{re.escape(str(v))}\b")
        expect(panneau.locator(".doute")).to_have_count(1)
        expect(panneau.locator("li").filter(has=p.locator(".doute"))).to_contain_text(re.compile("Numéro de CIN.*à vérifier", re.S))
        self.assertEqual(p.locator(".viseur hr").evaluate("e => { const s = getComputedStyle(e); return [s.height, s.animationName, s.animationDuration, s.animationIterationCount, s.animationDirection] }"),
                         ["4px", "balayage", "2.4s", "infinite", "alternate"])
        self.calme("/identite-carte")

    def une_pose_apres_l_autre(self, poses):
        """La pose suivante ne vient que lorsque le serveur accepte la photo ; à la fin, rien n'est resté dans le navigateur."""
        p = self.page
        self.jusqu_aux_poses(poses)
        expect(p.locator(".consigne")).to_have_text(CONSIGNES[poses[0]])
        self.assertEqual((self.traits("cours"), self.traits("fait")), (set(SECTEURS[poses[0]]), set()))
        self.calme(f"/pose-{poses[0]}")
        for svg in p.locator(".anneau > svg").all():
            self.assertEqual(svg.get_attribute("role"), "img")
            self.assertTrue(svg.get_attribute("aria-label"))
        with mock.patch.object(identity, "check_pose", return_value=(False, .01, .02)):
            self.pose(1)
            expect(p.get_by_role("alert")).to_contain_text("mauvaise pose")
        expect(p.locator(".pose-n")).to_have_text("Pose 1 sur 2")      # refusée : le guide n'avance pas de lui-même
        self.assertEqual(self.traits("fait"), set())
        self.pose(1)
        expect(p.locator(".pose-n")).to_have_text("Pose 2 sur 2")
        expect(p.locator(".consigne")).to_have_text(CONSIGNES[poses[1]])
        self.assertEqual((self.traits("cours"), self.traits("fait")), (set(SECTEURS[poses[1]]), set(SECTEURS[poses[0]])))
        expect(p.get_by_text("Présence : confirmée")).to_have_count(0)
        self.pose(2)
        expect(p.get_by_text("Visage : concordant")).to_be_visible()
        expect(p.get_by_text("Présence : confirmée")).to_be_visible()
        expect(p.get_by_text("IDENTITÉ VÉRIFIÉE")).to_be_visible()
        self.assertEqual((self.traits("cours"), self.traits("fait")), (set(), set(SECTEURS[poses[0]]) | set(SECTEURS[poses[1]])))
        self.calme("/poses-finies")
        self.assertEqual(p.evaluate("async () => [localStorage.length, sessionStorage.length, document.cookie, (await indexedDB.databases()).length]"), [0, 0, "", 0])

    def test_les_poses_gauche_et_haut(self):
        self.une_pose_apres_l_autre(("left", "up"))

    def test_les_poses_bas_et_droite(self):
        self.une_pose_apres_l_autre(("down", "right"))

    def test_la_maille_bouge_puis_s_arrete_en_mouvement_reduit(self):
        p = self.page
        maille = lambda: p.locator(".maille").inner_html()
        self.jusqu_aux_poses(("left", "up"))
        avant = maille()
        p.wait_for_timeout(700)
        self.assertNotEqual(maille(), avant)
        self.assertGreater(p.evaluate(test_medina.MOVING), 1)            # le balayage et la flèche
        p.emulate_media(reduced_motion="reduce")
        expect(p.locator(".maille .meridien").nth(1)).to_have_attribute("rx", "0")       # 30° - 30° : la pose atteinte, fixe
        avant = maille()
        p.wait_for_timeout(700)
        self.assertEqual((maille(), p.evaluate("document.getAnimations().length")), (avant, 0))
        self.assertEqual(p.locator(".fleche").evaluate("e => getComputedStyle(e).opacity"), "1")


if __name__ == "__main__":
    unittest.main()
