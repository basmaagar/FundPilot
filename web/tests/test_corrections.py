"""Ce que l'audit de l'interface a fait corriger, mesuré dans un vrai navigateur à 390 et 1280 px. Aucun agent ne tourne ici.
Avant :  cd web ; npm run build:e2e        Lancer, depuis la racine :  python -m web.tests.parcours web.tests.test_corrections"""
import re
import unittest
from unittest import mock

from api import test_e2e as E                              # d'abord : il neutralise les clés et n8n

from playwright.sync_api import expect

from services import portal
from services.texts import pname
from web.tests import mesures


@unittest.skipUnless((E.ROOT / "web" / "dist-e2e" / "index.html").exists(), "interface non construite (cd web ; npm run build:e2e)")
class TestCorrections(unittest.TestCase):
    setUp, shot, click, to_the_dossier = (getattr(E.TestJourney, n) for n in ("setUp", "shot", "click", "to_the_dossier"))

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


if __name__ == "__main__":
    unittest.main()
