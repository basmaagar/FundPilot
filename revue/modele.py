"""L'appel au modèle pendant une revue : 15 s par appel, une relance au plus (aucune après un délai dépassé), 60 s cumulées, arrêt immédiat.

Un appel tourne dans son propre fil : au délai, ou quand la personne arrête, on cesse d'attendre et sa réponse est perdue. Au premier échec, la
revue continue sans modèle (graphe.py). Rien ne part si le journal d'audit ne peut pas être écrit, ou si une donnée d'identité est encore lisible."""
import json
import os
import threading
import time

from agents.garde import REGLE_SYSTEME

MODELE, AUTOMATIQUE = "modele", "automatique"
APPEL_S, TOTAL_S, RELANCES = 15.0, 60.0, 1
RAISONS = {"cle": "aucune clé n'est configurée", "delai": "un appel a dépassé 15 secondes", "budget": "les 60 secondes de modèle sont épuisées", "erreur": "le modèle ne répond pas",
           "reponse": "la réponse du modèle est inutilisable", "journal": "le journal d'audit ne peut pas être écrit", "identite": "une donnée d'identité restait dans la demande",
           "injection": "un passage de vos documents ressemble à une consigne"}


class Indisponible(Exception):
    def __init__(self, raison):
        self.raison = raison
        super().__init__(RAISONS[raison])


class Arret(Exception):
    """La personne a pressé « Arrêter »."""


def mode_par_defaut(cle):
    """FUNDPILOT_REVUE_MODE (modele | automatique) ; sinon : modèle avec une clé, automatique sans. Sans clé, toujours automatique."""
    voulu = os.environ.get("FUNDPILOT_REVUE_MODE", "").strip().lower()
    return AUTOMATIQUE if not cle or voulu == AUTOMATIQUE else MODELE


class Gemini:
    """Le vrai modèle. Texte seulement : ce client ne sait pas envoyer d'image."""

    def __init__(self, cle):
        self.cle = cle

    def __call__(self, demande, systeme, delai):
        from rag import gemini
        return gemini.generate(demande, system=systeme, json_mode=True, key=self.cle, max_tokens=4096, temperature=0.2, timeout=delai, essais=1)


def _delai_depasse(e):
    return isinstance(e, TimeoutError) or "timeout" in str(e).lower() or "timed out" in str(e).lower()


class Appels:
    def __init__(self, modele, filtre, noter=lambda *a, **k: None, appel_s=APPEL_S, total_s=TOTAL_S, arret=None):
        self.modele, self.filtre, self.noter, self.appel_s, self.total_s = modele, filtre, noter, appel_s, total_s
        self.arret = arret or threading.Event()
        self.n, self.depense = 0, 0.0

    def demander(self, role, demande, systeme):
        """-> l'objet JSON répondu. Lève Indisponible, ou Arret."""
        if self.modele is None:
            raise Indisponible("cle")
        systeme = systeme + "\n" + REGLE_SYSTEME
        if self.filtre.fuites(demande) or self.filtre.fuites(systeme):
            raise Indisponible("identite")
        for essai in range(RELANCES + 1):
            reste = self.total_s - self.depense
            if reste <= 0:
                raise Indisponible("budget")
            try:
                return self._appel(role, demande, systeme, min(self.appel_s, reste), reste < self.appel_s)
            except Indisponible as e:
                if e.raison in ("delai", "budget", "journal") or essai == RELANCES:
                    raise

    def _appel(self, role, demande, systeme, delai, dernier):
        self.noter("appel_modele", "modele", role, "engage")                 # écrit avant de partir ; ErreurJournal devient Indisponible("journal")
        boite, fini = {}, threading.Event()

        def partir():
            try:
                boite["texte"] = self.modele(demande, systeme, delai)
            except Exception as e:
                boite["erreur"] = e
            finally:
                fini.set()
        self.n += 1
        t0, raison = time.monotonic(), None
        threading.Thread(target=partir, daemon=True).start()
        try:
            while not fini.wait(min(.05, max(.001, delai / 20))):
                if self.arret.is_set():
                    raison = "arret"
                    raise Arret
                if time.monotonic() - t0 >= delai:
                    raison = "budget" if dernier else "delai"
                    raise Indisponible(raison)
            if self.arret.is_set():
                raison = "arret"
                raise Arret
            if "erreur" in boite:
                raison = ("budget" if dernier else "delai") if _delai_depasse(boite["erreur"]) else "erreur"
                raise Indisponible(raison)
            try:
                out = json.loads(boite["texte"])
            except (TypeError, ValueError):
                out = None
            if not isinstance(out, dict):
                raison = "reponse"
                raise Indisponible(raison)
            return out
        finally:
            duree = min(time.monotonic() - t0, delai)
            self.depense += duree
            self.noter("appel_modele", "modele", role, "echec" if raison else "ok", duree_ms=round(duree * 1000), motif=raison)
