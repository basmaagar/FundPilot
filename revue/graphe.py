"""La boucle, en LangGraph :

    départ -> redacteur -> banquier -> revision -> verificateur --(point bloquant ou écart, et moins de 3 tours)--> redacteur
                                                        |
                                                        +--> fin

L'état partagé est la mémoire courte de la revue : versions, remarques, écarts, refus, tour. Une proposition ne devient une version qu'après le
Vérificateur. Un texte du modèle refusé a une seule nouvelle tentative ; ensuite, la section est laissée au code (criteres.corriger)."""
import json
from typing import TypedDict

from agents.garde import bloc
from agents.lg import END, START, StateGraph

from . import criteres as C
from . import verificateur as V
from .matiere import DOC_DE, NOMS, TITRES
from .modele import Indisponible
from .outils import BANQUIER, REDACTEUR, VERIFICATEUR, actions

TOURS = 3
REQUETES = ("funding ceiling amount cap guarantee rate own funds", "required eligibility turnover age sector company", "documents file application bank")
S_BANQUIER = ("Tu es chargé de crédit dans une banque marocaine. Tu relis un dossier de financement d'après la fiche du programme. Tu ne décides jamais de l'éligibilité ni de l'accord, "
              "tu ne calcules rien, tu n'inventes aucun chiffre. Tes remarques sont courtes, en français, et utiles au porteur de projet.")
S_REDACTEUR = ("Tu rédiges des dossiers de financement pour de très petites entreprises marocaines, en français sobre, à la troisième personne. Tu n'utilises que les nombres, noms et dates "
               "écrits dans les faits fournis, recopiés exactement. Tu n'ajoutes ni promesse, ni chiffre, ni client, ni calcul. Les étiquettes entre crochets se recopient telles quelles.")


class Etat(TypedDict, total=False):
    tour: int
    textes: dict            # la version en cours, toujours vérifiée
    remarques: list
    propositions: dict      # section -> texte, pas encore vérifié
    auteurs: dict           # section -> modele | code
    refus: dict             # section -> nombre de propositions du modèle rejetées
    ecarts: dict            # section -> écarts du dernier contrôle
    restants: list          # points bloquants qui tiennent encore


def _j(x):
    return json.dumps(x, ensure_ascii=False)


def construire(r):
    """r : la Revue (session.py), qui porte les outils, le modèle et le fil de messages."""
    o, m = r.outils, r.matiere

    def redacteur(e):
        tour = e["tour"] + 1
        r.tour = tour
        if tour == 1:
            r.faits = {"profil": o.lire_profil(), "calculs": o.lire_calculs(), "textes_valides": o.lire_textes_valides()}
            n = sum(bool(t) for t in e["textes"].values())
            r.dire(REDACTEUR, f"J'ouvre la version 1 : {', '.join(NOMS[d] for d in m.docs)}. {n} textes rédigés, tirés de vos réponses et des calculs.", outils=o.pastilles())
        else:
            n, k = sum(map(len, e["ecarts"].values())), len(e["restants"])
            quoi = [f"{n} écart(s) du vérificateur"] * bool(n) + [f"{k} point(s) bloquant(s)"] * bool(k)
            r.dire(REDACTEUR, "Je reprends le dossier : " + " et ".join(quoi) + ".")
        return {"tour": tour}

    def banquier(e):
        code, dites = C.controle(m, e["textes"], o.sources), None
        if r.modele_actif:
            criteres = [c for q in REQUETES for c in o.chercher_criteres(q)]
            criteres = list({c["id"]: c for c in criteres}.values())
            demande = ("Relis ce dossier et signale au plus six points, les plus utiles d'abord.\nFICHE DU PROGRAMME : " + _j(criteres) + "\nPIÈCES : " + _j(o.lister_pieces_deposees()) +
                       "\nCALCULS : " + _j(r.faits["calculs"]) + "\nDOSSIER : " + bloc(_j(o.lire_dossier(e["textes"])), "dossier") +
                       "\nDOCUMENTS : " + _j(m.docs) + "\nSECTIONS : " + _j({s: DOC_DE[s] for s in e["textes"]}) +
                       "\nSévérités : bloquant (la fiche l'exige et le dossier ne le montre pas), a_revoir, conseil. Pour une exigence de la fiche, donne sa source : l'identifiant du passage et un extrait "
                       "recopié mot pour mot. Sans source, la remarque est un simple conseil. "
                       "Réponds en JSON : {\"actions\": [{\"outil\": \"signaler\", \"document\": ..., \"section\": ..., \"severite\": ..., \"texte\": ..., \"source\": {\"id\": ..., \"extrait\": ...} ou null}]}")
            reponse = r.demander(BANQUIER, demande, S_BANQUIER)
            if reponse is not None:
                bonnes, refusees = actions(reponse, BANQUIER)
                r.refuser(BANQUIER, refusees)
                dites = [x for x in (o.signaler(a, e["textes"]) for a in bonnes[:6]) if x]
                # un point bloquant que le code voit dans la fiche est toujours dit, même si le modèle l'a passé sous silence
                dites = [x for x in code if x["severite"] == C.BLOQUANT] + dites
        if dites is None:
            dites = code
            o.appeles = [] if not r.modele_actif else o.appeles
            o._appel(BANQUIER, "liste_de_controle", lambda: True)
        dites = sorted(dites, key=lambda x: C.SEVERITES.index(x["severite"]))
        n = sum(x["severite"] == C.BLOQUANT for x in dites)
        texte = (f"J'ai lu la fiche du programme : {len(dites)} remarque(s), dont {n} bloquante(s)." if e["tour"] == 1 else
                 f"Je relis : il reste {n} point(s) bloquant(s)." if n else "Je relis : plus aucun point bloquant.") if dites else "J'ai lu la fiche du programme : aucune remarque."
        montrees = [x for x in dites if x["severite"] == C.BLOQUANT or x["texte"] not in r.dites]      # aux tours suivants, les mêmes conseils ne se répètent pas
        r.dites |= {x["texte"] for x in dites}
        r.dire(BANQUIER, texte, outils=o.pastilles(), remarques=montrees)
        return {"remarques": dites}

    def revision(e):
        textes, prop, auteurs = e["textes"], {}, {}
        barrees = {s for s, n in e["refus"].items() if n >= 2}
        if r.modele_actif and e["remarques"]:
            o.lire_calculs()
            retour = {s: [V.phrase(x) for x in xs] for s, xs in e["ecarts"].items() if s not in barrees}
            demande = ("Révise les textes du dossier pour répondre aux remarques. Ne réécris que les sections concernées, en gardant tous les faits de la version actuelle.\nFAITS : " +
                       bloc(_j(r.faits), "faits") + "\nVERSION ACTUELLE : " + bloc(_j(o.filtre.objet({s: t for s, t in textes.items() if s not in barrees})), "dossier") +
                       "\nTITRES : " + _j({s: TITRES[s] for s in textes if s not in barrees}) +
                       "\nREMARQUES : " + bloc(_j(o.filtre.objet([{k: x[k] for k in ("document", "section", "severite", "texte")} for x in e["remarques"]])), "remarques") +
                       ("\nTA PROPOSITION PRÉCÉDENTE A ÉTÉ REJETÉE. Dernière tentative, sans ces ajouts : " + bloc(_j(o.filtre.objet(retour)), "ecarts") if retour else "") +
                       "\nUne information qui manque ne s'invente pas : laisse alors la section telle quelle. Entre 40 et 150 mots par section. "
                       "Réponds en JSON : {\"actions\": [{\"outil\": \"ecrire_section\", \"section\": ..., \"texte\": ...}]}")
            reponse = r.demander(REDACTEUR, demande, S_REDACTEUR)
            if reponse is not None:
                bonnes, refusees = actions(reponse, REDACTEUR)
                r.refuser(REDACTEUR, refusees)
                for a in bonnes:
                    ecrit = o.ecrire_section(a, textes, barrees)
                    if ecrit and ecrit[1] != textes[ecrit[0]]:
                        prop[ecrit[0]], auteurs[ecrit[0]] = ecrit[1], "modele"
        for s, t in C.corriger(m, {**textes, **prop}, o.valides, sauf=prop).items():      # ce que le code sait compléter
            o._appel(REDACTEUR, "ecrire_section", lambda: True)
            prop[s], auteurs[s] = t, "code"
        if prop:
            v = r.version = r.version + 1
            r.dire(REDACTEUR, f"Version {v} proposée : {', '.join(TITRES[s] for s in prop)}. Ce que je ne trouve pas dans vos réponses reste à compléter par vous.", outils=o.pastilles(),
                   etiquette=f"v{v}", diffs=[{"document": DOC_DE[s], "section": s, "titre": TITRES[s], "avant": textes[s], "apres": t, "morceaux": V.difference_de_texte(textes[s], t)} for s, t in prop.items()])
        else:
            r.dire(REDACTEUR, "Rien à réécrire : les points qui restent demandent une information ou une pièce que vous seul pouvez donner." if e["remarques"] else "Rien à réécrire.", outils=o.pastilles())
        return {"propositions": prop, "auteurs": auteurs}

    def verificateur(e):
        prop, textes, refus = e["propositions"], dict(e["textes"]), dict(e["refus"])
        ecarts, controles = {}, []
        if prop:
            trouves, retires = o.comparer(prop, textes)
            for s, xs in trouves.items():
                if xs:
                    ecarts[s] = xs
                    refus[s] = refus.get(s, 0) + (e["auteurs"][s] == "modele")
                    r.ecarts += len(xs)
                    controles += [{"ok": False, "texte": f"{TITRES[s]} : {V.phrase(x)}"} for x in xs]
                    r.noter("texte_refuse", "code", s, "version_precedente", motifs=sorted({x["genre"] for x in xs}))
                else:
                    textes[s] = prop[s]
            genres = {x["genre"] for xs in ecarts.values() for x in xs}
            if V.NOMBRE not in genres:
                controles.append({"ok": True, "texte": "Chaque nombre vient des calculs ou de vos réponses."})
            if not genres & {V.NOM, V.DATE}:
                controles.append({"ok": True, "texte": "Aucun nom ni aucune date ajoutés."})
            if retires:
                controles.append({"ok": True, "texte": f"{retires} nombre(s) du texte d'origine ne sont plus dans la version révisée : relisez l'avant et l'après."})
            texte = (f"{sum(map(len, ecarts.values()))} écart(s) : {', '.join(TITRES[s] for s in ecarts)} rejeté(s), la version précédente reste." if ecarts else f"Contrôle terminé sur la version {r.version} : aucun écart.")
        else:
            texte = "Aucun texte nouveau à contrôler."
        restants = C.reste_bloquant(e["remarques"], m, textes, o.sources)
        r.dire(VERIFICATEUR, texte, outils=o.pastilles(), controles=controles)
        return {"textes": textes, "ecarts": ecarts, "refus": refus, "restants": restants}

    def suite(e):
        return "redacteur" if (e["ecarts"] or e["restants"]) and e["tour"] < TOURS else END

    g = StateGraph(Etat)
    for nom, fn in (("redacteur", redacteur), ("banquier", banquier), ("revision", revision), ("verificateur", verificateur)):
        g.add_node(nom, fn)
    g.add_edge(START, "redacteur")
    g.add_edge("redacteur", "banquier")
    g.add_edge("banquier", "revision")
    g.add_edge("revision", "verificateur")
    g.add_conditional_edges("verificateur", suite, {"redacteur": "redacteur", END: END})
    return g.compile()


def depart(textes):
    return {"tour": 0, "textes": dict(textes), "remarques": [], "propositions": {}, "auteurs": {}, "refus": {}, "ecarts": {}, "restants": []}


__all__ = ["Indisponible", "TOURS", "construire", "depart"]
