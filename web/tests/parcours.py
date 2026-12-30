"""Lance les parcours existants sans l'entrée « Le concept » : ils commencent à l'accueil, comme avant, et ne sont pas modifiés.
L'API sert alors web/dist-e2e (construit avec VITE_INTRO=0) à la place de web/dist ; le reste est l'application telle quelle.
Avant :  cd web ; npm run build ; npm run build:e2e
Lancer, depuis la racine :  python -m web.tests.parcours            (tout)
                            python -m web.tests.parcours api.test_e2e.TestJourney.test_…"""
import sys
import unittest

from services import test_services  # noqa: F401 - d'abord : il neutralise les clés et n8n

from api import app as web

ALL = ["api.test_e2e", "web.tests.test_medina", "web.tests.test_controle", "web.tests.test_pistes", "web.tests.test_corrections", "web.tests.test_choix", "web.tests.test_revue"]
DIST = web.ROOT / "web" / "dist-e2e"

if __name__ == "__main__":
    if not (DIST / "index.html").exists():
        sys.exit("web/dist-e2e absent : cd web ; npm run build:e2e")
    web.DIST = DIST
    unittest.main(module=None, argv=["parcours", *(sys.argv[1:] or ALL)])
