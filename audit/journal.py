"""L'écriture du journal. Une seule opération : `ajouter`. Aucune modification ni suppression n'existe ici, et la base les refuse (déclencheurs)."""
import hashlib
import json
import re
import secrets
import sqlite3
import threading

from .base import ErreurJournal, connecter, maintenant
from .masque import Masque

GENESE = "0" * 64
COLONNES = ("id", "horodatage", "id_depot", "id_session", "type", "acteur", "cible", "resultat", "detail", "empreinte_precedente")


def empreinte(ligne):
    """SHA-256 de tout le contenu de la ligne et de l'empreinte de la ligne précédente du même dépôt."""
    return hashlib.sha256(json.dumps([ligne[c] for c in COLONNES], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def nouvel_id(prefixe):
    """Un pseudonyme aléatoire : il ne vient d'aucune donnée de la personne."""
    return f"{prefixe}_{secrets.token_hex(8)}"


class Journal:
    def __init__(self, id_depot=None, id_session=None, valeurs=(), chemin=None):
        self.id_depot, self.id_session = id_depot or nouvel_id("depot"), id_session or nouvel_id("session")
        for i in (self.id_depot, self.id_session):
            if not re.fullmatch(r"[a-z]{3,12}_[0-9a-f]{16}", i):
                raise ValueError("identifiant du journal : un pseudonyme de nouvel_id(), jamais une donnée")
        self._masque, self._verrou, self.chemin = Masque(valeurs), threading.Lock(), chemin
        self._cx = connecter(chemin)

    def ajouter(self, type, acteur, cible="", resultat="", **detail):
        """Écrit un évènement (masqué) et le rend durable avant de revenir. -> son identifiant. Lève ErreurJournal si l'écriture échoue."""
        ligne = {"horodatage": maintenant(), "id_depot": self.id_depot, "id_session": self.id_session, "type": type, "acteur": acteur, "cible": self._masque.texte(cible),
                 "resultat": self._masque.texte(resultat, 40), "detail": json.dumps(self._masque.detail(detail), ensure_ascii=False, separators=(",", ":"))}
        with self._verrou:
            try:
                self._cx.execute("BEGIN IMMEDIATE")        # un seul écrivain à la fois : la chaîne ne peut pas se dédoubler
                try:
                    n = self._cx.execute("SELECT seq FROM sqlite_sequence WHERE name = 'evenements'").fetchone()
                    avant = self._cx.execute("SELECT empreinte FROM evenements WHERE id_depot = ? ORDER BY id DESC LIMIT 1", (self.id_depot,)).fetchone()
                    ligne.update(id=(n[0] if n else 0) + 1, empreinte_precedente=avant[0] if avant else GENESE)
                    ligne["empreinte"] = empreinte(ligne)
                    noms = (*COLONNES, "empreinte")
                    self._cx.execute(f"INSERT INTO evenements ({', '.join(noms)}) VALUES ({', '.join('?' * len(noms))})", [ligne[c] for c in noms])
                    self._cx.execute("COMMIT")
                except BaseException:
                    if self._cx.in_transaction:
                        self._cx.execute("ROLLBACK")
                    raise
            except sqlite3.Error as e:
                raise ErreurJournal(f"journal d'audit indisponible ({e.__class__.__name__})") from None
        return ligne["id"]

    def fermer(self):
        self._cx.close()
