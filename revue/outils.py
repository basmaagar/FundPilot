"""Les outils des agents. Chaque appel est filtré (entrée et sortie), noté dans audit/ (rôle, outil, durée, résultat, jamais le contenu) et montré.

Qui les appelle : le code fait les lectures, toujours les mêmes, avant de consulter le modèle ; le modèle ne peut demander que `signaler` (Banquier)
et `ecrire_section` (Rédacteur), sur des documents et des sections connus. Tout autre nom est refusé : un ordre glissé dans un document n'a aucun
outil à actionner. Aucun outil n'envoie, n'accepte ni ne remplace quoi que ce soit."""
import re
import time

from agents.garde import detecter

from . import verificateur as V
from .criteres import BLOQUANT, CONSEIL, SEVERITES, remarque
from .matiere import DOC_DE, NOMS

REDACTEUR, BANQUIER, VERIFICATEUR = "redacteur", "banquier", "verificateur"
PERMIS = {REDACTEUR: "ecrire_section", BANQUIER: "signaler"}
MAX_ACTIONS = 12
_VERDICT = re.compile(r"\b(?:in)?eligib\w*|\b(?:dossier|demande|credit|pret)\b[^.]{0,30}\b(?:refuse|rejete|accepte|accorde|approuve)", re.I)
SECTIONS_FR = {"overview": "présentation", "terms": "conditions financières", "eligibility": "conditions", "documents": "pièces", "how_to_apply": "dépôt", "caveats": "points à vérifier"}


def suspect(texte):
    """Les motifs d'injection d'un texte. Une adresse seule est ordinaire dans un dossier (et le filtre la retire déjà)."""
    return [m for m in detecter(texte) if m != "adresse_inconnue"]


class Sources:
    """Les citations de la base de connaissances, pour ce programme seulement."""

    def __init__(self, programme, references, chercheur):
        self.pid, self.nom, self.refs, self.chercheur = programme["id"], programme.get("name_fr") or programme["name"], references, chercheur
        self.fiches = {c["chunk_id"]: c for c in chercheur.chunks if c["program_id"] == self.pid}

    def section(self, section):
        c = self.fiches.get(f"{self.pid}::{section}")
        if not c or not c["sources"]:
            return self.reference(None)
        s = c["sources"][0]
        return {"fiche": SECTIONS_FR[section], "titre": s["title"], "date": s["date"], "url": s["url"]}

    def reference(self, source_id):
        s = self.refs.get(source_id)
        return {"fiche": "conditions", "titre": s["title"], "date": s["date"], "url": s["url"]} if s else None

    def chercher(self, requete, k=3):
        """Recherche par mots-clés dans la base locale : aucune requête ne sort de la machine."""
        return self.chercheur.search_ex(requete, k, {"program_id": [self.pid]}, provider="aucun")[0]


class Outils:
    """Les outils d'une revue. `noter` écrit dans audit/ ; `appeles` alimente les pastilles du message en cours."""

    def __init__(self, matiere, sources, filtre, valides=None, noter=lambda *a, **k: None, controler_arret=lambda: None):
        self.m, self.sources, self.filtre, self.valides, self.noter, self.stop = matiere, sources, filtre, dict(valides or {}), noter, controler_arret
        self.appeles, self.vus, self.brut = [], {}, []       # brut : les sorties des outils du Rédacteur, non filtrées, pour le Vérificateur

    def _appel(self, role, outil, fn, *args):
        self.stop()
        t0, resultat = time.monotonic(), "echec"
        try:
            out = fn(*args)
            resultat = "refuse" if out is None else "ok"
            return out
        finally:
            if outil not in self.appeles:
                self.appeles.append(outil)
            self.noter("action_agent" if resultat != "refuse" else "action_refusee", "code", role, resultat, outil=outil, duree_ms=round((time.monotonic() - t0) * 1000))

    def pastilles(self):
        out, self.appeles = self.appeles, []
        return out

    def _lecture(self, outil, lignes):
        """Garde la sortie telle quelle pour le Vérificateur, la rend filtrée pour l'agent."""
        self.brut += [x for x in lignes if x not in self.brut]
        return self.filtre.objet(lignes)

    # ---------------------------------------------------------------- Rédacteur
    def lire_profil(self):
        return self._appel(REDACTEUR, "lire_profil", lambda: self._lecture("lire_profil", self.m.lire_profil()))

    def lire_calculs(self):
        return self._appel(REDACTEUR, "lire_calculs", lambda: self._lecture("lire_calculs", self.m.lire_calculs()))

    def lire_textes_valides(self):
        return self._appel(REDACTEUR, "lire_textes_valides", lambda: self._lecture("lire_textes_valides", list(self.valides.values())))

    def ecrire_section(self, args, textes, interdites=()):
        """Une proposition, jamais un remplacement. -> (section, texte), ou None si elle ne vise pas un texte révisable."""
        def ecrire():
            section, texte = args.get("section"), args.get("texte")
            if not isinstance(section, str) or section not in textes or section in interdites or args.get("document") not in (None, DOC_DE[section]):
                return None
            if not isinstance(texte, str) or not 20 <= len(texte.strip()) <= 4000 or suspect(texte):
                return None
            return section, re.sub(r"[ \t]+", " ", self.filtre.restaurer(self.filtre.texte(texte))).strip()
        return self._appel(REDACTEUR, "ecrire_section", ecrire)

    # ---------------------------------------------------------------- Banquier
    def chercher_criteres(self, requete):
        def chercher():
            trouves = self.sources.chercher(self.filtre.texte(requete))
            for c in trouves:
                self.vus[c["chunk_id"]] = c
            return self.filtre.objet([{"id": c["chunk_id"], "texte": c["text"][:1800]} for c in trouves])
        return self._appel(BANQUIER, "chercher_criteres", chercher)

    def lister_pieces_deposees(self):
        return self._appel(BANQUIER, "lister_pieces_deposees", lambda: self.filtre.objet([{"piece": p["label"], "obligatoire": bool(p["required"]), "deposee": bool(p["provided"])} for p in self.m.pieces]))

    def lire_dossier(self, textes):
        return self._appel(BANQUIER, "lire_dossier", lambda: self.filtre.objet({NOMS[d]: {s: textes[s] for s in textes if DOC_DE[s] == d} for d in self.m.docs}))

    def signaler(self, args, textes):
        """Une remarque du modèle. Sa source ne compte que si le passage cité est mot pour mot dans la fiche. Une remarque qui rend un verdict, promet,
        ou avance un nombre qui n'est nulle part est écartée."""
        def signaler():
            texte, severite, doc, section = args.get("texte"), args.get("severite"), args.get("document"), args.get("section")
            if not isinstance(texte, str) or not 10 <= len(texte.strip()) <= 400 or severite not in SEVERITES or doc not in self.m.docs:
                return None
            texte = self.filtre.restaurer(re.sub(r"\s+", " ", texte).strip())
            connu = [*self.m.lire_calculs(), *self.m.lire_profil(), *textes.values(), *(c["text"] for c in self.vus.values())]
            if suspect(texte) or _VERDICT.search(V.plat(texte)) or V.comparer_nombres(texte, connu) or V.forme(texte):
                return None
            return remarque(doc, severite, texte, self._citation(args.get("source")), section=section if DOC_DE.get(section) == doc else None, origine="modele")
        return self._appel(BANQUIER, "signaler", signaler)

    def _citation(self, source):
        if not isinstance(source, dict):
            return None
        c, extrait = self.vus.get(source.get("id")) if isinstance(source.get("id"), str) else None, source.get("extrait")
        serre = lambda t: re.sub(r"\W+", " ", V.plat(t)).strip()
        if not c or not isinstance(extrait, str) or len(serre(extrait)) < 15 or serre(extrait) not in serre(c["text"]):
            return None
        return self.sources.section(c["section"])

    # ---------------------------------------------------------------- Vérificateur
    def comparer(self, textes, avant):
        """Les trois outils du Vérificateur sur chaque texte proposé. -> {section: [écarts]}"""
        sources = [*self.brut, *avant.values()]
        dossier = [self.m.rec, self.m.ctx["promoter_name"], self.m.ctx["company"]]
        nombres = self._appel(VERIFICATEUR, "comparer_nombres", lambda: {s: V.comparer_nombres(t, sources) for s, t in textes.items()})
        noms = self._appel(VERIFICATEUR, "comparer_noms_dates", lambda: {s: V.comparer_noms_dates(t, sources) for s, t in textes.items()})
        retires = self._appel(VERIFICATEUR, "difference_de_texte", lambda: {s: V.nombres_retires(avant[s], t) for s, t in textes.items()})
        # une liste de pièces n'est pas une phrase : la proportion de petits mots n'y dit rien
        reste = {s: [e for e in V.verifier(t, sources, dossier, s != "pieces") if e["genre"] not in (V.NOMBRE, V.NOM, V.DATE)] for s, t in textes.items()}
        return {s: nombres[s] + noms[s] + reste[s] for s in textes}, sum(retires.values())


def actions(reponse, role):
    """Les actions d'une réponse du modèle qui visent l'outil permis à ce rôle. -> (arguments, nombre d'actions refusées)"""
    brutes = reponse.get("actions")
    brutes = [a for a in brutes if isinstance(a, dict)] if isinstance(brutes, list) else []
    bonnes = [a for a in brutes[:MAX_ACTIONS] if a.get("outil") == PERMIS[role]]
    return bonnes, len(brutes) - len(bonnes)


__all__ = ["BLOQUANT", "CONSEIL", "Outils", "Sources", "actions", "suspect"]
