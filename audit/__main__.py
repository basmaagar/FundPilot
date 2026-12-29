"""python -m audit verifier | exporter [--format csv] [--depot ID] [--type T] [--depuis D] [--jusqu-a D] | purger [--jours N] | supprimer ID"""
import argparse
import sys

from . import lecture, maintenance


def main():
    ap = argparse.ArgumentParser(prog="python -m audit", description=__doc__)
    sp = ap.add_subparsers(dest="quoi", required=True)
    sp.add_parser("verifier")
    e = sp.add_parser("exporter")
    e.add_argument("--format", choices=["json", "csv"], default="json")
    for o in ("--depot", "--type", "--depuis", "--jusqu-a"):
        e.add_argument(o)
    sp.add_parser("purger").add_argument("--jours", type=int)
    sp.add_parser("supprimer").add_argument("depot")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.quoi == "verifier":
        v = lecture.verifier_chaine()
        print(f"{v.lignes} ligne(s), chaîne intacte." if v.ok else f"ALTÉRATION : ligne {v.premiere_alteree}, {v.motif}.")
        return 0 if v.ok else 1
    if a.quoi == "exporter":
        print(lecture.exporter(a.format, id_depot=a.depot, type=a.type, depuis=a.depuis, jusqu_a=a.jusqu_a))
    elif a.quoi == "purger":
        print(f"{len(maintenance.purger(a.jours))} dépôt(s) effacé(s).")
    else:
        if input(f"Effacer définitivement le journal du dépôt {a.depot} ? Tapez OUI : ").strip() != "OUI":
            print("Rien n'a été effacé.")
            return 1
        print(f"{maintenance.supprimer_depot(a.depot, demande_utilisateur=True)} ligne(s) effacée(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
