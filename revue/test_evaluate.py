"""L'évaluation : dossiers fictifs reproductibles, garde-fou des appels réels, tableau.   python -m unittest revue.test_evaluate"""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services import test_services as T  # noqa: F401 - d'abord : il neutralise les clés

from rag import gemini
from revue import evaluate as EV


class TestEvaluate(unittest.TestCase):
    def refuse(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(gemini, "_post", side_effect=AssertionError("appel réel")), self.assertRaises(SystemExit):
            EV.main(list(argv))
        return err.getvalue()

    def test_aucun_appel_reel_sans_le_demander_ni_pendant_les_tests(self):
        self.assertIn("--reel", self.refuse("--mode", "modele"))
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "cle-fausse"}):
            self.assertIn("pendant les tests", self.refuse("--mode", "modele", "--reel"))
        self.assertIn("--mode modele", self.refuse("--reel"))

    def test_les_dossiers_couvrent_les_programmes_et_les_profils(self):
        lot = EV.dossiers(15)
        self.assertEqual((len({p["id"] for p, _, _ in lot}), len({n for _, n, _ in lot})), (14, 6))      # Tahfiz ne demande aucun document que FundPilot rédige

    def test_le_tableau_est_range_et_garde_l_autre_mode(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
            f = Path(tmp) / "revue.md"
            EV.ranger("## Avec modèle\nancien\n", "modele", f)
            lignes = EV.main(["--dossiers", "2", "--sortie", str(f)])
            t = f.read_text(encoding="utf-8")
        self.assertEqual([x["etat"] for x in lignes], ["terminee", "terminee"])
        for mot in ("ancien", "Score moyen avant", "Score moyen après", "Écarts attrapés", "Taux de repli", "2 dossiers fictifs"):
            self.assertIn(mot, t)


if __name__ == "__main__":
    unittest.main()
