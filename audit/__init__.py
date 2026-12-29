"""Le journal d'audit local (SQLite) : ce que l'agent a fait, refusé, bloqué ou demandé, sans aucune donnée personnelle. Voir audit/README.md.

    journal.Journal       l'écriture : `ajouter`, rien d'autre
    lecture               requêtes, export masqué, `verifier_chaine`
    maintenance           effacement d'un dépôt à la demande de la personne, purge de fin de conservation"""
from .base import ErreurJournal, chemin_base
from .journal import Journal, nouvel_id

__all__ = ["ErreurJournal", "Journal", "chemin_base", "nouvel_id"]
