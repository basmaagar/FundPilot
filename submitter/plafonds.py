"""Les plafonds de dépense d'un dépôt. Chaque défaut est bas et se change par une variable d'environnement (entier positif ; sinon le défaut s'applique).

Un plafond de l'agent (étapes, durée, tentatives, fichiers) arrête l'exécution. Un plafond du modèle (appels, jetons) la laisse aux règles, comme un quota
atteint. Un compteur arrêté le reste : seule une nouvelle décision de la personne (un nouveau départ) en crée un autre."""
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace

VARIABLES = {"etapes": "FUNDPILOT_MAX_ETAPES", "duree_s": "FUNDPILOT_MAX_DUREE_S", "appels": "FUNDPILOT_MAX_APPELS_MODELE", "jetons": "FUNDPILOT_MAX_JETONS",
             "tentatives": "FUNDPILOT_MAX_TENTATIVES", "fichiers": "FUNDPILOT_MAX_FICHIERS"}
LIBELLES = {"etapes": "{} étapes", "duree_s": "{} secondes de travail", "appels": "{} appels au modèle", "jetons": "{} jetons du modèle",
            "tentatives": "{} tentatives sur la même étape", "fichiers": "{} fichiers joints"}


@dataclass(frozen=True)
class Plafonds:
    etapes: int = 90            # une demande complète en prend moins de 60
    duree_s: int = 600          # sans compter l'attente de la personne (approbation, vérification « robot »)
    appels: int = 80
    jetons: int = 300_000
    tentatives: int = 5         # échecs de la même action sur le même champ
    fichiers: int = 25

    @classmethod
    def depuis_env(cls, max_steps=None):
        lus = {}
        for f in fields(cls):
            v = os.environ.get(VARIABLES[f.name], "").strip()
            if v.isdecimal() and int(v) > 0:
                lus[f.name] = int(v)
        p = cls(**lus)
        return replace(p, etapes=min(p.etapes, max_steps)) if max_steps else p


class PlafondAtteint(Exception):
    """`modele` : le plafond ne concerne que le modèle, les règles peuvent continuer."""

    def __init__(self, nom, valeur, modele=False):
        self.nom, self.valeur, self.modele = nom, valeur, modele
        super().__init__("plafond atteint : " + LIBELLES[nom].format(valeur))


class Compteur:
    def __init__(self, plafonds=None, noter=None, horloge=time.monotonic):
        self.p, self.noter, self.horloge = plafonds or Plafonds.depuis_env(), noter, horloge
        self.etapes = self.appels = self.jetons = self.fichiers = 0
        self.echecs, self.atteint = {}, None
        self._debut, self._attente, self._pauses = horloge(), 0.0, 0

    # ---------------------------------------------------------------- temps
    def duree(self):
        return self.horloge() - self._debut - self._attente

    @contextmanager
    def pause(self):
        """La personne réfléchit : ce temps n'est pas celui de l'agent."""
        t0, dehors = self.horloge(), self._pauses == 0
        self._pauses += 1
        try:
            yield
        finally:
            self._pauses -= 1
            if dehors:
                self._attente += self.horloge() - t0

    # ---------------------------------------------------------------- contrôles, toujours AVANT l'action
    def _lever(self, nom, modele=False):
        e = PlafondAtteint(nom, getattr(self.p, nom), modele)
        if not modele:
            self.atteint = e
        if self.noter:
            self.noter("plafond_atteint", nom, "regles_seules" if modele else "arret", "code", plafond=e.valeur, **self.etat())
        raise e

    def verifier(self):
        if self.atteint:
            raise self.atteint
        if self.duree() > self.p.duree_s:
            self._lever("duree_s")

    def etape(self):
        self.verifier()
        if self.etapes >= self.p.etapes:
            self._lever("etapes")
        self.etapes += 1

    def tentative(self, cle, modele=False):
        if self.echecs.get((cle, modele), 0) >= self.p.tentatives:
            self._lever("tentatives", modele)

    def echec(self, cle, modele=False):
        self.echecs[(cle, modele)] = self.echecs.get((cle, modele), 0) + 1

    def fichier(self):
        if self.fichiers >= self.p.fichiers:
            self._lever("fichiers")
        self.fichiers += 1

    def avant_appel(self, estimation):
        self.verifier()
        if self.appels >= self.p.appels:
            self._lever("appels", True)
        if self.jetons + estimation > self.p.jetons:
            self._lever("jetons", True)
        self.appels += 1

    def apres_appel(self, jetons):
        self.jetons += jetons

    def etat(self):
        return {"etapes": self.etapes, "duree_s": round(self.duree()), "appels": self.appels, "jetons": self.jetons, "fichiers": self.fichiers}


def message(e, envoi_demande=False):
    """Ce que lit la personne."""
    fait = ("L'envoi avait été demandé, mais aucun récépissé ne s'est affiché : vérifiez sur le portail avant de recommencer." if envoi_demande
            else "Rien n'a été envoyé ; vos réponses et vos pièces sont conservées pour cette session.")
    return f"Le plafond de {LIBELLES[e.nom].format(e.valeur)} est atteint, l'agent s'est arrêté. {fait} Il ne repart que si vous le relancez."
