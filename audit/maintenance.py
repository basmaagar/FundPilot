"""Les deux seuls effacements possibles, toujours d'un dépôt ENTIER : à la demande explicite de la personne, ou en fin de conservation.

La base refuse DELETE et UPDATE à tout le monde, ce module compris. Il recopie donc les dépôts gardés dans une table neuve, à l'identique (mêmes
identifiants, mêmes empreintes, mêmes déclencheurs), qui remplace l'ancienne dans une seule transaction. Chaque dépôt a sa propre chaîne : celles qui
restent sont intactes. L'opération est inscrite dans `suppressions` (pseudonyme, motif, nombre de lignes), elle aussi en ajout seul."""
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from .base import ErreurJournal, chemin_base, connecter, iso, maintenant

JOURS = 30


def jours_de_conservation():
    v = os.environ.get("FUNDPILOT_AUDIT_JOURS", "").strip()
    return int(v) if v.isdecimal() and int(v) > 0 else JOURS


def _plages(ids):
    out = []
    for i in ids:
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return ",".join(f"{a}-{b}" if a != b else str(a) for a, b in out)


def _retirer(choisir, motif, chemin):
    """`choisir(cx)` -> les dépôts à effacer, lus dans la même transaction. -> {dépôt: lignes effacées}"""
    if not os.path.exists(chemin or chemin_base()):
        return {}
    with closing(connecter(chemin)) as cx:
        try:
            cx.execute("BEGIN IMMEDIATE")
            try:
                faits = {}
                for depot in choisir(cx):
                    ids = [r[0] for r in cx.execute("SELECT id FROM evenements WHERE id_depot = ? ORDER BY id", (depot,))]
                    if ids:
                        faits[depot] = len(ids)
                        cx.execute("INSERT INTO suppressions (horodatage, id_depot, motif, lignes, plages) VALUES (?, ?, ?, ?, ?)", (maintenant(), depot, motif, len(ids), _plages(ids)))
                if faits:
                    schema = cx.execute("SELECT type, sql FROM sqlite_master WHERE tbl_name = 'evenements' AND sql IS NOT NULL").fetchall()
                    table = next(s for t, s in schema if t == "table")
                    cx.execute(re.sub(r'(?i)^CREATE TABLE "?evenements"?', "CREATE TABLE evenements_gardes", table, count=1))
                    cx.execute("INSERT INTO sqlite_sequence (name, seq) SELECT 'evenements_gardes', seq FROM sqlite_sequence WHERE name = 'evenements'")
                    cx.execute(f"INSERT INTO evenements_gardes SELECT * FROM evenements WHERE id_depot NOT IN ({', '.join('?' * len(faits))}) ORDER BY id", list(faits))
                    cx.execute("DROP TABLE evenements")
                    cx.execute("ALTER TABLE evenements_gardes RENAME TO evenements")
                    for t, s in schema:
                        if t != "table":
                            cx.execute(s)
                cx.execute("COMMIT")
            except BaseException:
                if cx.in_transaction:
                    cx.execute("ROLLBACK")
                raise
            if faits:
                cx.execute("PRAGMA wal_checkpoint(TRUNCATE)")          # l'ancien contenu ne reste pas non plus dans le fichier -wal
            return faits
        except sqlite3.Error as e:
            raise ErreurJournal(f"effacement impossible ({type(e).__name__})") from None


def supprimer_depot(id_depot, *, demande_utilisateur, chemin=None):
    """Efface tout un dépôt. Seulement si la personne vient de le demander. -> nombre de lignes effacées."""
    if demande_utilisateur is not True:
        raise ValueError("un dépôt ne s'efface que sur demande explicite de la personne")
    return _retirer(lambda cx: [id_depot], "demande_utilisateur", chemin).get(id_depot, 0)


def purger(jours=None, chemin=None):
    """Efface les dépôts dont le DERNIER évènement a plus de `jours` jours (FUNDPILOT_AUDIT_JOURS, 30 par défaut). -> {dépôt: lignes}"""
    limite = iso(datetime.now(timezone.utc) - timedelta(days=jours or jours_de_conservation()))
    return _retirer(lambda cx: [r[0] for r in cx.execute("SELECT id_depot FROM evenements GROUP BY id_depot HAVING MAX(horodatage) < ?", (limite,)).fetchall()], "conservation", chemin)
