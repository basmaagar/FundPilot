"""La revue du dossier vue des écrans : démarrer, suivre, arrêter, puis accepter, garder ou modifier. La revue vit dans la session (ss["revues"]) et
disparaît avec elle. Les documents du dossier ne changent que dans `accepter`, après un clic."""
from dossier import agent as dag
from revue import verificateur as V
from revue.matiere import DOC_DE, DOCS, TITRES, Matiere
from revue.modele import AUTOMATIQUE, MODELE, Gemini, mode_par_defaut
from revue.session import EN_COURS, TERMINEE, Revue

from . import ServiceError, runtime, snippets
from .texts import SOURCES

CHOIX = {"accepter": "acceptee", "garder": "gardee", "modifier": "modifiee"}
REUTILISABLES = {"projet": "project_description", "profil": "cv_profile"}      # section -> sorte de texte réutilisable
MAX = 4000


def modele_de(cle):
    return Gemini(cle) if cle else None


def _entree(ss, rid):
    for pid, e in (ss.get("revues") or {}).items():
        if e["revue"].id == rid:
            return pid, e
    raise ServiceError("Cette revue n'existe plus.")


def demarrer(desk, cle, mode=None):
    ss, pid = desk.ss, desk.pid
    out = ss.get("dossier_out", {}).get(pid)
    if (ss.get("build", {}).get(pid) or {}).get("running"):
        raise ServiceError("Attendez la fin de la construction du dossier.")
    if not out or not out.get("contexte"):
        raise ServiceError("Construisez d'abord le dossier : la revue relit les documents construits.")
    if not set(DOCS) & set(out["doc_ids"]):
        raise ServiceError("Ce dossier ne contient ni business plan, ni prévisions financières, ni CV : il n'y a rien à relire.")
    if mode not in (None, MODELE, AUTOMATIQUE):
        raise ServiceError("Mode inconnu.")
    if mode == MODELE and not cle:
        raise ServiceError("Le mode modèle demande une clé Gemini. La revue sans modèle reste possible.")
    avant = ss.setdefault("revues", {}).get(pid)
    if avant and avant["revue"].etat == EN_COURS:
        raise ServiceError("Une revue est déjà en cours pour ce dossier.")
    mode = mode or mode_par_defaut(cle)
    pieces = [{"id": n["id"], "label": n["label"], "required": n["required"], "provided": n["id"] in desk.held} for n in desk.needs]
    r = Revue(Matiere(out["contexte"], out["doc_ids"], pieces), runtime.get_retriever(), SOURCES, mode, modele_de(cle) if mode == MODELE else None, snippets.texts())
    ss["revues"][pid] = {"revue": r, "base": out}
    return r.demarrer()


def vue(ss, rid, apres=0):
    pid, e = _entree(ss, rid)
    r = e["revue"]
    v = r.vue(max(0, apres))
    v["programme"] = pid
    v["perimee"] = e["base"] is not ss.get("dossier_out", {}).get(pid)      # le dossier a été reconstruit depuis
    v["avertissements"] = e.get("avertissements", [])
    finaux = e.get("finaux") or {}
    v["reutilisables"] = [{"kind": k, "label": snippets.KINDS[k], "text": finaux[s]} for s, k in REUTILISABLES.items() if finaux.get(s)]
    return v


def arreter(ss, rid):
    _entree(ss, rid)[1]["revue"].arreter()


def accepter(ss, rid, choix, textes=None):
    """La décision de la personne, une seule fois. « garder » ne touche à rien ; les deux autres refont les seuls documents relus, sans modèle."""
    pid, e = _entree(ss, rid)
    r, out = e["revue"], ss.get("dossier_out", {}).get(pid)
    if choix not in CHOIX:
        raise ServiceError("Choix inconnu.")
    if r.etat != TERMINEE or r.decision:
        raise ServiceError("Il n'y a pas de version à accepter pour cette revue.")
    if choix != "garder" and e["base"] is not out:
        raise ServiceError("Le dossier a été reconstruit depuis cette revue. Relancez-la pour l'appliquer.")
    finaux, avertis = dict(r.resultat["textes"]), []
    if choix == "modifier":
        finaux, avertis = _a_la_main(r, finaux, textes)
    if not r.decider(CHOIX[choix]):
        raise ServiceError("Cette revue est déjà close.")
    if choix == "garder":
        return
    try:
        changes = {s: t for s, t in finaux.items() if t != r.matiere.origine[s]}
        ctx = dag.contexte_revise(out["contexte"], changes)
        docs = {DOC_DE[s] for s in changes}
        neuf = {**out, "contexte": ctx, "files": {**out["files"], **dag.fichiers(ctx, [d for d in out["doc_ids"] if d in docs])}}
    except Exception:
        r.annuler_decision()                                 # rien n'a été posé : la personne peut recommencer
        raise
    ss["dossier_out"][pid] = e["base"] = neuf
    e.update(finaux={s: finaux[s] for s in REUTILISABLES if s in finaux}, avertissements=avertis)


def _a_la_main(r, finaux, textes):
    """Les textes corrigés par la personne. Ses mots sont gardés ; ce que le Vérificateur ne retrouve pas est seulement signalé."""
    if not isinstance(textes, dict) or not set(textes) <= set(finaux) or not all(isinstance(t, str) for t in textes.values()):
        raise ServiceError("Texte inconnu.")
    propres = {s: t.replace("\r\n", "\n").strip() for s, t in textes.items()}
    for s, t in propres.items():
        if len(t) > MAX:
            raise ServiceError(f"« {TITRES[s]} » dépasse {MAX} caractères.")
        if not t and r.matiere.origine[s]:
            raise ServiceError(f"« {TITRES[s]} » est vide. Gardez au moins une phrase.")
    sources = [*r.outils.brut, *r.matiere.origine.values()]
    avertis = [f"{TITRES[s]} : {V.phrase(x)}" for s, t in propres.items() if t and t != finaux[s] for x in V.verifier(t, sources, [r.matiere.rec], s != "pieces")]
    return {**finaux, **propres}, avertis[:12]


def resume(ss, pid, cle):
    """Ce que l'écran Dossier sait d'une revue sans la relire."""
    out, e = ss.get("dossier_out", {}).get(pid), (ss.get("revues") or {}).get(pid)
    docs = [d for d in DOCS if out and out.get("contexte") and d in out["doc_ids"]]
    return {"possible": bool(docs), "documents": len(docs), "modele": bool(cle), "defaut": mode_par_defaut(cle), "id": e["revue"].id if e else ""}


def oublier(ss):
    """Fin de session, ou identité effacée : les revues s'arrêtent et leurs messages disparaissent."""
    for e in (ss.pop("revues", None) or {}).values():
        e["revue"].arreter()
