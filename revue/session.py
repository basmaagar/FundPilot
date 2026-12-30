"""Une revue : son fil d'exécution, ses messages (en mémoire seulement), l'arrêt, et la décision de la personne.

Les documents d'origine ne sont jamais touchés ici. `resultat` porte des textes proposés ; services/revue.py ne les pose dans le dossier qu'après un clic."""
import logging
import secrets
import threading
import time

from audit import ErreurJournal, Journal, nouvel_id

from . import criteres as C
from . import graphe
from .filtre import Filtre
from .matiere import DOCS, NOMS, TITRES
from .modele import APPEL_S, AUTOMATIQUE, MODELE, RAISONS, TOTAL_S, Appels, Arret, Indisponible
from .outils import BANQUIER, REDACTEUR, VERIFICATEUR, Outils, Sources, suspect

log = logging.getLogger("fundpilot.revue")
EN_COURS, TERMINEE, ARRETEE, ERREUR = "en_cours", "terminee", "arretee", "erreur"


class Revue:
    def __init__(self, matiere, chercheur, references, mode=AUTOMATIQUE, modele=None, valides=None, appel_s=APPEL_S, total_s=TOTAL_S):
        """modele : une fonction (demande, système, délai) -> texte JSON, ou None. valides : les textes réutilisables, {sorte: texte}."""
        self.id, self.matiere, self.demande = secrets.token_urlsafe(16), matiere, mode
        self.etat, self.decision, self.bascule = EN_COURS, None, None
        self.tour, self.version, self.ecarts, self.tours_max = 0, 1, 0, graphe.TOURS
        self.dites, self.faits, self.messages, self.resultat, self.duree = set(), {}, [], None, 0.0
        self._arret, self._verrou, self._fil, self._journal = threading.Event(), threading.Lock(), None, None
        self._ids = nouvel_id("revue"), nouvel_id("session")
        filtre = Filtre(matiere.ctx.get("identity"), matiere.rec, matiere.ctx.get("promoter_name", ""))
        sources = Sources(matiere.programme, references, chercheur)
        self.outils = Outils(matiere, sources, filtre, valides, self.noter, self._point)
        self.appels = Appels(modele, filtre, self._noter_appel, appel_s, total_s, self._arret)
        self.modele_actif = mode == MODELE and modele is not None
        if mode == MODELE and modele is None:
            self.bascule = "cle"

    # ---------------------------------------------------------------- déroulement
    def demarrer(self):
        self._fil = threading.Thread(target=self.executer, daemon=True)
        self._fil.start()
        return self

    def executer(self):
        t0 = time.monotonic()
        try:
            try:
                self._journal = Journal(*self._ids)
            except ErreurJournal:
                self._basculer("journal")
            self.noter("action_agent", "utilisateur", "revue", "debut", mode=self.mode)
            if self.bascule:                                 # demandé avec modèle, impossible dès le départ
                self._dire_bascule()
            self._chercher_consignes()
            avant = self.matiere.origine
            fin = graphe.construire(self).invoke(graphe.depart(avant), {"configurable": {"thread_id": self.id}, "recursion_limit": 40})
            self._point()
            self._conclure(avant, fin)
        except Arret:
            self._finir(ARRETEE)
        except Exception as e:
            log.error("revue : %s", type(e).__name__)        # le type seul : un message pourrait contenir un texte du dossier
            self._finir(ERREUR)
        finally:
            self.duree = time.monotonic() - t0
            self.noter("action_agent", "code", "revue", self.etat, tours=self.tour, appels=self.appels.n, duree_ms=round(self.duree * 1000), mode=self.mode, motif=self.bascule)
            if self._journal:
                self._journal.fermer()
                self._journal = None
        return self

    def _conclure(self, avant, fin):
        m, apres = self.matiere, fin["textes"]
        n0, n1 = C.notes(m, avant), C.notes(m, apres)
        scores = [{"document": d, "nom": NOMS[d], "avant": n0[d], "apres": n1[d]} for d in m.docs]
        # ce qui reste vrai après la révision : une remarque du code dont le critère est maintenant rempli ne se répète pas
        encore = {(x["critere"], x["texte"]) for x in C.controle(m, apres, self.outils.sources)}
        restants = [x for x in fin["remarques"] if x["origine"] == "modele" or (x["critere"], x["texte"]) in encore]
        changes = [s for s in avant if apres[s] != avant[s]]
        with self._verrou:
            if self._arret.is_set():
                raise Arret
            self.resultat = {"scores": scores, "restants": restants, "textes": apres, "changes": changes,
                             "documents": [{"id": d, "nom": NOMS[d], "sections": [{"id": s, "titre": TITRES[s], "avant": avant[s], "apres": apres[s]} for s in DOCS[d]]} for d in m.docs]}
            bloquants = sum(x["severite"] == C.BLOQUANT for x in restants)
            suite = f" {bloquants} point(s) bloquant(s) demandent encore une réponse de votre part." if bloquants else ""
            self._ajouter("resultat", (f"{len(m.docs)} document(s) relu(s), {len(changes)} texte(s) révisé(s)." if changes else f"{len(m.docs)} document(s) relu(s), aucun texte à changer.") +
                          suite + " Rien n'est remplacé sans votre accord.", scores=scores)
            self.etat = TERMINEE

    def _finir(self, etat):
        with self._verrou:
            if self.etat == EN_COURS:
                self.etat = etat

    def _point(self):
        """Passé avant chaque outil et chaque message : après « Arrêter », plus rien ne se fait."""
        if self._arret.is_set():
            raise Arret

    def _chercher_consignes(self):
        """Un document qui porte un ordre est lu comme une donnée. Le modèle est tout de même écarté : la suite se fait en code seul."""
        m = self.matiere
        textes = [*m.origine.values(), *m.lire_profil(), *self.outils.valides.values(), *(i.get("label", "") for i in m.rec.get("investment_items") or [])]
        motifs = sorted({x for t in textes for x in suspect(t)})
        if motifs:
            self.noter("injection_suspectee", "code", "document", "ignoree", motifs=motifs)
            if self.modele_actif:
                self._basculer("injection")
                self._dire_bascule()

    # ---------------------------------------------------------------- modèle
    @property
    def mode(self):
        return MODELE if self.modele_actif else AUTOMATIQUE

    def _basculer(self, raison):
        if self.modele_actif:
            self.modele_actif, self.bascule = False, raison

    def _dire_bascule(self):
        self.dire("systeme", f"La revue continue sans modèle : {RAISONS[self.bascule]}. Le banquier automatique applique la liste de contrôle de la fiche.")

    def demander(self, role, demande, systeme):
        """La réponse du modèle, ou None : la revue est alors passée en mode sans modèle, pour de bon, et le fil le dit."""
        try:
            return self.appels.demander(role, demande, systeme)
        except Indisponible as e:
            self.noter("plafond_atteint" if e.raison in ("delai", "budget") else "erreur", "code", "modele", "regles_seules", motif=e.raison)
            self._basculer(e.raison)
            self._dire_bascule()
            return None

    def refuser(self, role, n):
        for _ in range(min(n, 5)):
            self.noter("action_refusee", "modele", role, "refusee", motif="outil_non_permis")

    # ---------------------------------------------------------------- journal et messages
    def noter(self, type, acteur, cible, resultat, **detail):
        """audit/ : rôle, outil, durée, résultat, compteurs, mode ; jamais un texte. Sans journal, le modèle est écarté ; le code, qui n'envoie rien, continue."""
        if self._journal:
            try:
                self._journal.ajouter(type, acteur, cible, resultat, **detail)
            except ErreurJournal:
                self._basculer("journal")

    def _noter_appel(self, *a, **k):
        if not self._journal:
            raise Indisponible("journal")
        try:
            self._journal.ajouter(*a, **k)
        except ErreurJournal:
            if a[3] == "engage":                             # avant le départ : rien ne part. Après : l'appel est fait et annoncé
                raise Indisponible("journal") from None

    def dire(self, role, texte, **suite):
        self._point()
        with self._verrou:
            if self._arret.is_set():
                raise Arret
            self._ajouter(role, texte, **suite)

    def _ajouter(self, role, texte, **suite):
        nom = {REDACTEUR: "Rédacteur", BANQUIER: self.banquier, VERIFICATEUR: "Vérificateur", "systeme": "Revue", "resultat": "Résultat"}[role]
        self.messages.append({"n": len(self.messages) + 1, "role": role, "nom": nom, "tour": self.tour, "texte": texte, "etiquette": "", "outils": [], "remarques": [], "diffs": [], "controles": [],
                              "scores": [], **suite})

    @property
    def banquier(self):
        return "Banquier" if self.modele_actif else "Banquier automatique"

    # ---------------------------------------------------------------- gestes de la personne
    def arreter(self):
        """Immédiat, à toute phase, même revue finie tant que rien n'est décidé. Les versions proposées sont oubliées ; les documents n'ont pas bougé."""
        with self._verrou:
            if self.decision or self.etat in (ARRETEE, ERREUR):
                return
            self._arret.set()
            self.etat, self.resultat = ARRETEE, None
        self._noter_apres("arret_utilisateur", "revue", "arret")

    def decider(self, decision):
        """Une seule décision par revue finie. -> vrai si elle est prise maintenant."""
        with self._verrou:
            if self.etat != TERMINEE or self.decision:
                return False
            self.decision = decision
        self._noter_apres("action_agent", "revue", decision)
        return True

    def annuler_decision(self):
        with self._verrou:
            self.decision = None

    def _noter_apres(self, type, cible, resultat):
        try:
            j = Journal(*self._ids)
            try:
                j.ajouter(type, "utilisateur", cible, resultat, tours=self.tour, appels=self.appels.n, mode=self.mode)
            finally:
                j.fermer()
        except ErreurJournal as e:
            log.error("revue : %s", e)

    def attendre(self, delai=None):
        if self._fil:
            self._fil.join(delai)

    def vue(self, apres=0):
        with self._verrou:
            return {"id": self.id, "etat": self.etat, "decision": self.decision, "mode": self.mode, "bascule": RAISONS[self.bascule] if self.bascule else "", "banquier": self.banquier,
                    "tour": self.tour, "tours_max": self.tours_max, "appels": self.appels.n, "secondes": round(self.appels.depense), "plafond_appel_s": round(self.appels.appel_s),
                    "plafond_total_s": round(self.appels.total_s), "evenements": [x for x in self.messages if x["n"] > apres],
                    "resultat": {k: self.resultat[k] for k in ("documents", "restants", "changes", "scores")} if self.resultat else None}
