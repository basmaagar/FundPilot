"""L'écran Piste dans un vrai navigateur : badge et filtre de type, préférences, durée, « où déposer », « autres voies ».
Même montage que api/test_e2e.py.  Lancer, depuis la racine :  python -m web.tests.parcours web.tests.test_pistes"""
import re
import unittest

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from kb import financement as fin
from web.tests import test_medina                         # le module, pas la classe : ses tests ne doivent pas tourner deux fois
from web.tests.test_telephone import LUM


@unittest.skipUnless((E.ROOT / "web" / "dist" / "index.html").exists(), "interface non construite (cd web ; npm run build)")
class TestPistes(unittest.TestCase):
    setUp, shot, click, fits = E.TestJourney.setUp, E.TestJourney.shot, E.TestJourney.click, test_medina.TestMedina.fits

    def to_the_priority(self, turnover="1500000"):
        p = self.page
        p.goto("/objectif")
        p.get_by_role("button", name=re.compile("équip", re.I)).first.click()
        p.get_by_role("button", name="Société (SARL)").click()
        for label, value in (("Coût total", "2000000"), ("Part que vous", "400000"), ("Il y a combien", "2")):
            p.get_by_label(re.compile("^" + label)).fill(value)
        if turnover:
            p.get_by_label(re.compile("^Chiffre d’affaires")).fill(turnover)
        else:
            p.get_by_label(re.compile("^Ou une tranche")).select_option(label="De 1 à 10 MDH")
            self.fits("/objectif-tranche")
        self.click("Continuer")
        expect(p.get_by_role("group", name="Vos préférences (facultatif)")).to_be_visible()

    def to_the_routes(self, **kw):
        self.to_the_priority(**kw)
        self.page.get_by_role("button", name=re.compile("^Montant le plus élevé")).click()
        self.click("Voir mes pistes maintenant")
        expect(self.page.locator(".routes > li").first).to_be_visible()

    def test_each_card_has_its_type_and_each_filter_shows_its_count(self):
        p = self.page
        self.to_the_routes()
        cards = p.locator(".routes > li")
        total = cards.count()
        for i in range(total):
            self.assertGreater(cards.nth(i).locator(".badge.type").count(), 0)
        filters = p.get_by_role("group", name="Filtrer par type de financement").get_by_role("button")
        names = filters.all_inner_texts()
        self.assertEqual(names[0].strip(), "Tous les types")
        labels = {fr for fr, _ in fin.TYPES.values()}
        for i in range(1, len(names)):
            label, n = re.fullmatch(r"\s*(.+) \((\d+)\)\s*", names[i]).groups()
            self.assertIn(label, labels)
            self.assertGreater(int(n), 0)
            filters.nth(i).click()
            expect(filters.nth(i)).to_have_attribute("aria-pressed", "true")
            expect(cards).to_have_count(int(n))
            expect(cards.filter(has=p.locator(".badge.type", has_text=label))).to_have_count(int(n))
        filters.first.click()
        expect(cards).to_have_count(total)
        self.assertEqual(p.locator(".badge.type:not(:has(svg))").filter(has_not_text="non précisé").count(), 0)      # un dessin et un mot
        p.evaluate("() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => 0))).then(() => 0)")      # les couleurs finales, pas celles d'une transition
        self.assertEqual([b for b in p.evaluate(LUM) if float(b[2]) < 4.5], [])
        self.fits("/objectif-types")
        self.assertEqual((self.problems, self.outside), ([], []))

    def test_the_preferences_sort_and_hide_nothing_for_good(self):
        p = self.page
        self.to_the_routes()
        cards = p.locator(".routes > li")
        total = cards.count()
        p.get_by_label("Besoin").select_option(label="Subvention")
        more = p.get_by_role("button", name=re.compile("^Voir aussi les autres types"))
        expect(more).to_be_visible()
        shown = p.locator(".routes > li:not(.ineligible)")
        for i in range(shown.count()):
            expect(shown.nth(i).locator(".badge.type").filter(has_text="Subvention ou prime")).to_have_count(1)
        more.click()
        expect(cards).to_have_count(total)
        p.get_by_label("Quelle durée visez-vous ?").select_option(label="Moyen (plus d'un an, jusqu'à 7 ans)")
        expect(p.get_by_text("des repères de FundPilot, pas des catégories officielles")).to_be_visible()
        expect(cards).to_have_count(total)
        self.fits("/objectif-preferences")

    def test_where_to_apply_and_the_other_ways(self):
        p = self.page
        self.to_the_routes(turnover=None)
        expect(p.get_by_text("Où déposer").first).to_be_visible()
        ways = p.get_by_role("region", name="Autres voies")
        for title in ("Financement participatif", "Investisseurs au capital", "Apport personnel"):
            expect(ways.get_by_role("heading", name=title)).to_be_visible()
        self.assertGreaterEqual(ways.locator(".cite a").count(), 4)
        expect(p.locator(".routes > li").filter(has_text="Durée du crédit").first).to_be_visible()
        self.fits("/objectif-autres-voies")
        self.click("EN")
        expect(p.get_by_role("region", name="Other routes")).to_be_visible()

    def test_the_need_can_be_said_before_the_criterion(self):
        p = self.page
        self.to_the_priority()
        p.get_by_label("Besoin").select_option(label="Prêt d'honneur")
        self.fits("/objectif-priorite")
        expect(p.get_by_label("Besoin")).to_have_value("pret_honneur")


if __name__ == "__main__":
    unittest.main()
