"""Contrôle de sécurité du dépôt : secrets (gitleaks), paquets Python (pip-audit) et npm (npm audit). Il lit et il liste ; il ne corrige, n'installe ni ne modifie rien.
Lancer :  .\\tools\\securite.ps1   ou   sh tools/securite.sh   (« --indexe » : seulement les secrets des fichiers prêts à être commités)
Installer les outils :  winget install Gitleaks.Gitleaks   et   pipx install pip-audit   (macOS : brew install gitleaks pip-audit)
Code de sortie : 0 rien trouvé, 1 quelque chose à regarder, 2 un contrôle n'a pas pu être fait.

Réseau : pip-audit et npm audit envoient à PyPI et à npm les noms et versions des paquets installés ; gitleaks ne sort pas de cet ordinateur.
Un secret trouvé n'est jamais affiché : seulement la règle, le fichier et le commit."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = {"gitleaks": "winget install Gitleaks.Gitleaks   (macOS : brew install gitleaks ; Linux : https://github.com/gitleaks/gitleaks/releases)",
             "pip-audit": "pipx install pip-audit   (ou : python -m pip install pip-audit, dans un autre environnement que celui du projet)",
             "npm": "installez Node.js"}
OK, TROUVE, IMPOSSIBLE = 0, 1, 2


class Absent(Exception):
    pass


class Echec(Exception):
    pass


def outil(nom):
    p = shutil.which(nom)
    if not p:
        raise Absent(f"{nom} n'est pas installé : {INSTALLER[nom]}")
    return p


def lancer(cmd, cwd=ROOT):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Echec(type(e).__name__) from None


def lire_json(texte):
    try:
        return json.loads(texte)
    except ValueError:
        raise Echec("réponse illisible (réseau ?)") from None


def secrets(indexe=False, racine=ROOT):
    """gitleaks sur tout l'historique (toutes les branches), ou sur ce qui est indexé. -> les lignes à afficher, jamais le secret."""
    exe = outil("gitleaks")
    with tempfile.TemporaryDirectory() as d:
        rapport = Path(d) / "r.json"
        quoi = ["--pre-commit", "--staged"] if indexe else ["--log-opts=--all"]
        r = lancer([exe, "git", str(racine), *quoi, "--redact=100", "--no-banner", "--exit-code=7", "--report-format=json", f"--report-path={rapport}"], racine)
        if r.returncode not in (0, 7) or not rapport.exists():
            raise Echec("gitleaks n'a pas pu lire le dépôt")
        trouves = lire_json(rapport.read_text(encoding="utf-8") or "[]") or []
    return sorted({f"{t['RuleID']} : {t['File']}:{t['StartLine']}" + (f" (commit {t['Commit'][:8]})" if t.get("Commit") else "") for t in trouves})


def paquets_du_projet():
    """Le dossier des paquets de l'environnement du projet (.venv), sinon ceux du Python qui lance ce script."""
    for motif in ("Lib/site-packages", "lib/python*/site-packages"):
        for p in (ROOT / ".venv").glob(motif):
            return p
    import sysconfig
    return sysconfig.get_paths()["purelib"]


def python():
    r = lancer([outil("pip-audit"), "--path", str(paquets_du_projet()), "-f", "json", "--progress-spinner", "off"])
    out = []
    for p in lire_json(r.stdout).get("dependencies", []):
        for v in p.get("vulns", []):
            mieux = ", ".join(v.get("fix_versions") or []) or "aucune version corrigée connue"
            out.append(f"{p['name']} {p['version']} : {v['id']}" + (f" ({', '.join(v['aliases'])})" if v.get("aliases") else "") + f" ; corrigé dans {mieux}")
    return out


def npm():
    """Lecture seule : jamais `npm audit fix`, jamais --force."""
    exe = outil("npm")
    if not (ROOT / "web" / "package-lock.json").exists():
        raise Echec("web/package-lock.json est absent")
    data = lire_json(lancer([exe, "audit", "--json"], ROOT / "web").stdout)
    if "vulnerabilities" not in data:
        raise Echec("npm audit n'a pas répondu (réseau ?)")
    return [f"{nom} {v.get('range', '')} : gravité {v.get('severity', '?')}" + (" ; une version corrigée existe" if v.get("fixAvailable") else "") for nom, v in sorted(data["vulnerabilities"].items())]


CONTROLES = (("Secrets dans l'historique (gitleaks)", secrets), ("Paquets Python (pip-audit)", python), ("Paquets npm de web/ (npm audit)", npm))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--indexe", action="store_true", help="seulement les secrets des fichiers indexés (utilisé par le crochet de pré-commit)")
    a = ap.parse_args(argv)
    controles = (("Secrets dans les fichiers indexés (gitleaks)", lambda: secrets(indexe=True)),) if a.indexe else CONTROLES
    code, resume = OK, []
    for titre, faire in controles:
        print(f"\n== {titre}", flush=True)
        try:
            lignes = faire()
        except (Absent, Echec) as e:
            print(f"   NON FAIT : {e}")
            code, etat = IMPOSSIBLE, "NON FAIT"
        else:
            for x in lignes:
                print("   - " + x)
            print(f"   {len(lignes)} résultat(s)" if lignes else "   Rien trouvé.")
            code, etat = max(code, TROUVE if lignes else OK), f"{len(lignes)} à regarder" if lignes else "rien trouvé"
        resume.append((titre, etat))
    print("\n== Résumé")
    for titre, etat in resume:
        print(f"   {titre} : {etat}")
    print("   Rien n'a été modifié. Une mise à jour se décide et se teste à la main." if not a.indexe else "")
    return code


if __name__ == "__main__":
    os.environ["PYTHONUTF8"] = "1"                           # pour les outils lancés d'ici
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
