"""La lecture du journal : requêtes, export masqué et vérification de la chaîne. La connexion refuse toute écriture (query_only)."""
import csv
import io
import json
import sqlite3
from collections import namedtuple
from contextlib import closing
from datetime import datetime

from .base import ErreurJournal, chemin_base, connecter, iso
from .journal import COLONNES, GENESE, empreinte
from .masque import Masque

Verification = namedtuple("Verification", "ok lignes premiere_alteree motif")


def _date(d):
    return iso(d) if isinstance(d, datetime) else d


def _lire(sql, args=(), chemin=None):
    p = chemin or chemin_base()
    try:
        with open(p, "rb"):
            pass
    except FileNotFoundError:
        return []                                          # rien n'a encore été journalisé
    except OSError:
        raise ErreurJournal("journal d'audit illisible") from None
    with closing(connecter(p, lecture=True)) as cx:
        try:
            return [dict(r) for r in cx.execute(sql, args)]
        except sqlite3.Error as e:
            raise ErreurJournal(f"journal d'audit illisible ({type(e).__name__})") from None


def evenements(id_depot=None, type=None, depuis=None, jusqu_a=None, chemin=None):
    """Les évènements d'un dépôt, d'un type ou d'une période (datetime ou texte ISO en UTC ; `jusqu_a` exclu), du plus ancien au plus récent."""
    ou, args = [], []
    for clause, v in (("id_depot = ?", id_depot), ("type = ?", type), ("horodatage >= ?", _date(depuis)), ("horodatage < ?", _date(jusqu_a))):
        if v is not None:
            ou.append(clause)
            args.append(v)
    lignes = _lire("SELECT * FROM evenements" + (" WHERE " + " AND ".join(ou) if ou else "") + " ORDER BY id", args, chemin)
    for r in lignes:
        r["detail"] = json.loads(r["detail"])
    return lignes


def suppressions(chemin=None):
    return _lire("SELECT * FROM suppressions ORDER BY id", (), chemin)


def etapes(id_depot, chemin=None):
    """Ce qu'affiche le journal de l'écran Envoi : une ligne par action terminée, dans la forme que l'écran connaît."""
    out = []
    for r in evenements(id_depot, chemin=chemin):
        d = r["detail"]
        if r["type"] in ("action_agent", "action_refusee") and "i" in d:
            out.append({"i": d["i"], "tool": d.get("outil"), "ok": r["resultat"] == "ok", "label": r["cible"] or None, "error": d.get("error"), "source": d.get("source"),
                        "document": d.get("document"), "file": d.get("fichier"), "kind": d.get("genre"), "submit": d.get("envoi")})
    return out


def plafond_en_cours(id_depot, chemin=None):
    """Le dernier arrêt sur un plafond que la personne n'a pas levé par une nouvelle décision. -> l'évènement, ou None."""
    arret = None
    for r in evenements(id_depot, chemin=chemin):
        if r["type"] == "plafond_atteint" and r["resultat"] == "arret":
            arret = r
        elif r["type"] == "consentement" and r["cible"] == "reprise" and r["acteur"] == "utilisateur" and r["resultat"] == "accorde":
            arret = None
    return arret


def exporter(format="json", chemin=None, **filtre):
    """Le journal en texte JSON ou CSV, masqué une seconde fois (une ligne écrite par un autre programme ne passe pas telle quelle)."""
    m, lignes = Masque(), evenements(chemin=chemin, **filtre)
    for r in lignes:
        r["cible"], r["resultat"], r["detail"] = m.texte(r["cible"]), m.texte(r["resultat"], 40), m.detail(r["detail"])
    if format == "json":
        return json.dumps(lignes, ensure_ascii=False, indent=2)
    if format != "csv":
        raise ValueError("format : json ou csv")
    out = io.StringIO()
    w = csv.writer(out)
    noms = (*COLONNES, "empreinte")
    w.writerow(noms)
    for r in lignes:
        r["detail"] = json.dumps(r["detail"], ensure_ascii=False)
        w.writerow([("'" + str(r[c]) if str(r[c]).startswith(("=", "+", "-", "@")) else r[c]) for c in noms])      # un tableur n'y lira pas une formule
    return out.getvalue()


def _plages(textes):
    out = set()
    for t in textes:
        for p in filter(None, t.split(",")):
            a, _, b = p.partition("-")
            out.update(range(int(a), int(b or a) + 1))
    return out


def verifier_chaine(chemin=None):
    """Recalcule toutes les empreintes. -> Verification(ok, lignes, premiere_alteree, motif) : le plus petit identifiant en cause, None si tout est intact.

    Une ligne modifiée ne correspond plus à son empreinte ; une ligne retirée casse la suivante de son dépôt et laisse un trou dans les identifiants
    qui n'est pas dans `suppressions`."""
    lignes = _lire("SELECT * FROM evenements ORDER BY id", (), chemin)
    seq = _lire("SELECT seq FROM sqlite_sequence WHERE name = 'evenements'", (), chemin)
    precedente, fautes = {}, []
    for r in lignes:
        if empreinte(r) != r["empreinte"]:
            fautes.append((r["id"], "contenu modifié"))
        elif r["empreinte_precedente"] != precedente.get(r["id_depot"], GENESE):
            fautes.append((r["id"], "la ligne précédente a changé ou disparu"))
        precedente[r["id_depot"]] = r["empreinte"]
    absentes = set(range(1, (seq[0]["seq"] if seq else 0) + 1)) - {r["id"] for r in lignes} - _plages(s["plages"] for s in suppressions(chemin))
    if absentes:
        fautes.append((min(absentes), "ligne disparue"))
    premiere = min(fautes, default=(None, ""))
    return Verification(not fautes, len(lignes), *premiere)
