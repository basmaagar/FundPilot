"""Ouverture de la base : chemin, mode WAL, migrations versionnées."""
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

ICI = Path(__file__).resolve().parent
ATTENTE_S = 10                                             # un autre processus écrit : on attend, on n'abandonne pas l'écriture


class ErreurJournal(Exception):
    """Le journal ne peut pas être écrit ou lu. L'agent s'arrête : pas d'action sans trace."""


def chemin_base():
    """FUNDPILOT_AUDIT_DB, sinon data/audit/journal.sqlite (dossier jamais versionné)."""
    return Path(os.environ.get("FUNDPILOT_AUDIT_DB") or ICI.parent / "data" / "audit" / "journal.sqlite")


def maintenant():
    return iso(datetime.now(timezone.utc))


def iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def migrations():
    out = [(int(m[1]), f) for f in sorted((ICI / "migrations").glob("*.sql")) if (m := re.match(r"(\d{4})_", f.name))]
    assert [n for n, _ in out] == list(range(1, len(out) + 1)), "migrations : numéros manquants ou en double"
    return out


def _instructions(sql):
    """Les instructions d'un fichier, une à une (executescript validerait la transaction en cours)."""
    tampon = ""
    for ligne in sql.splitlines():
        if ligne.lstrip().startswith("--"):
            continue
        tampon += ligne + "\n"
        if sqlite3.complete_statement(tampon):
            yield tampon.strip()
            tampon = ""


def _migrer(cx):
    if cx.execute("PRAGMA user_version").fetchone()[0] >= len(migrations()):
        return
    cx.execute("BEGIN IMMEDIATE")
    try:
        faite = cx.execute("PRAGMA user_version").fetchone()[0]       # un autre processus a pu passer avant nous
        for n, f in migrations():
            if n > faite:
                for instruction in _instructions(f.read_text(encoding="utf-8")):
                    cx.execute(instruction)
                cx.execute(f"PRAGMA user_version = {n}")
        cx.execute("COMMIT")
    except BaseException:
        cx.execute("ROLLBACK")
        raise


def _wal(cx):
    for essai in range(100):                               # le passage en WAL ne respecte pas toujours le délai d'attente
        try:
            cx.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if essai == 99:
                raise
            time.sleep(0.05)


def connecter(chemin=None, lecture=False):
    p = Path(chemin or chemin_base())
    try:
        if not lecture:
            p.parent.mkdir(parents=True, exist_ok=True)
        cx = sqlite3.connect(p, timeout=ATTENTE_S, isolation_level=None, check_same_thread=False)
        try:
            cx.row_factory = sqlite3.Row
            _wal(cx)
            cx.execute("PRAGMA synchronous = FULL")
            cx.execute("PRAGMA secure_delete = ON")
            _migrer(cx)
            if lecture:
                cx.execute("PRAGMA query_only = ON")
        except BaseException:
            cx.close()
            raise
        return cx
    except (sqlite3.Error, OSError) as e:
        raise ErreurJournal(f"journal d'audit indisponible ({type(e).__name__})") from None
