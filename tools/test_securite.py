"""Le contrôle de sécurité, sans réseau : les outils sont remplacés, sauf gitleaks et git s'ils sont installés (ils ne sortent pas de l'ordinateur).
Lancer :  python -m unittest tools.test_securite"""
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools import securite as S

PIP = {"dependencies": [{"name": "sain", "version": "1", "vulns": []}, {"name": "vieux", "version": "2.0", "vulns": [{"id": "PYSEC-1", "aliases": ["CVE-1"], "fix_versions": ["2.1"]}]}]}
NPM = {"vulnerabilities": {"truc": {"severity": "high", "range": "<3", "fixAvailable": True}}}


class TestSecurite(unittest.TestCase):
    def main(self, *argv, gitleaks=(), pip=PIP, npm=NPM, absents=()):
        self.cmds = []

        def lancer(cmd, cwd=None):
            self.cmds.append(cmd)
            if cmd[0] == "gitleaks":
                Path(next(x for x in cmd if x.startswith("--report-path="))[14:]).write_text(json.dumps(list(gitleaks)), encoding="utf-8")
                return SimpleNamespace(returncode=7 if gitleaks else 0, stdout="")
            return SimpleNamespace(returncode=1, stdout=json.dumps(pip if cmd[0] == "pip-audit" else npm) if (pip if cmd[0] == "pip-audit" else npm) is not None else "panne")
        with mock.patch.object(S, "lancer", lancer), mock.patch.object(S.shutil, "which", lambda n: None if n in absents else n), redirect_stdout(io.StringIO()) as out:
            return S.main(list(argv)), out.getvalue()

    def test_il_liste_et_ne_corrige_rien(self):
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("vieux 2.0 : PYSEC-1 (CVE-1) ; corrigé dans 2.1", out)
        self.assertIn("truc <3 : gravité high", out)
        self.assertNotIn("sain", out)
        self.assertIn("Résumé", out)
        for c in self.cmds:
            self.assertFalse({"--force", "fix", "--fix", "install", "update"} & set(c), c)

    def test_rien_a_signaler(self):
        self.assertEqual(self.main(pip={"dependencies": []}, npm={"vulnerabilities": {}})[0], 0)

    def test_un_secret_n_est_jamais_affiche(self):
        code, out = self.main("--indexe", gitleaks=[{"RuleID": "generic-api-key", "File": "a.json", "StartLine": 3, "Commit": "abcdef1234567", "Secret": "tres-secret", "Match": "x=tres-secret"}])
        self.assertEqual((code, len(self.cmds)), (1, 1))
        self.assertIn("generic-api-key : a.json:3 (commit abcdef12)", out)
        self.assertNotIn("tres-secret", out)
        self.assertIn("--redact=100", self.cmds[0])

    def test_un_controle_non_fait_n_est_pas_un_succes(self):
        code, out = self.main(absents=("gitleaks",), pip={"dependencies": []}, npm={"vulnerabilities": {}})
        self.assertEqual(code, 2)
        self.assertIn("winget install Gitleaks.Gitleaks", out)
        self.assertEqual(self.main(pip=None, npm={"vulnerabilities": {}})[0], 2)              # pas de réponse
        self.assertEqual(self.main(pip={"dependencies": []}, npm={"message": "ENOTFOUND"})[0], 2)

    @unittest.skipUnless(shutil.which("gitleaks"), "gitleaks n'est pas installé")
    def test_le_vrai_gitleaks_arrete_un_secret_indexe_ou_deja_commite(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=d, check=True, capture_output=True)
            git("init", "-q")
            faux = "ghp_" + "a8Kd93LmQz71XvBn4RtYw20PsEuHc6JgFi5T"            # inventé, écrit en deux morceaux pour ne pas être signalé ici
            (Path(d) / "config.py").write_text(f'token = "{faux}"\n')
            git("add", ".")
            trouve = S.secrets(indexe=True, racine=d)
            self.assertEqual(len(trouve), 1)
            self.assertNotIn(faux, trouve[0])
            git("commit", "-qm", "x")
            (Path(d) / "config.py").write_text("token = lire()\n")
            git("commit", "-qam", "y")
            self.assertEqual(S.secrets(indexe=True, racine=d), [])
            self.assertEqual(len(S.secrets(racine=d)), 1)                             # l'historique le garde


if __name__ == "__main__":
    unittest.main()
