"""Mesure la revue sur des dossiers fictifs, et range le tableau dans docs/mesures/revue.md.

    python -m revue.evaluate --dossiers 12 --mode automatique
    python -m revue.evaluate --mode modele --limite 5 --reel       # appelle vraiment Gemini : 60 s de modèle par dossier au plus

--reel est exigé pour appeler le modèle, et refusé dans un test. Les dossiers croisent les programmes dont FundPilot rédige les documents, quatre
projets et six profils (complet, sans apport, apport faible, montant trop élevé, textes courts, plan déséquilibré). Toutes les identités sont inventées."""
import argparse
import copy
import os
import re
import statistics
import sys
import tempfile
from datetime import date
from pathlib import Path

from dossier import agent as dag
from dossier import pieces as dpieces
from dossier import sample
from dossier import templates
from kb import documents as kbdocs
from kb import eligibility as elig

from .matiere import DOCS, NOMS, Matiere
from .modele import APPEL_S, AUTOMATIQUE, MODELE, TOTAL_S, Gemini
from .session import TERMINEE, Revue

SORTIE = Path(__file__).resolve().parent.parent / "docs" / "mesures" / "revue.md"
KB = elig.load_kb()
ENTETE = """# Mesures de la revue du dossier

Une section par mode, réécrite à chaque lancement de `python -m revue.evaluate`. Les dossiers et les identités sont fictifs.
La note compte dix critères objectifs par document (`revue/criteres.py`) ; elle dit si une information est présente et cohérente, pas si le projet est bon.

À lire avec prudence : le Rédacteur automatique complète justement ce que la grille vérifie (part de l'apport, mensualité, pièces, lecture des tableaux). Le gain mesure donc
des informations ajoutées, tirées des calculs et des réponses, pas une qualité d'écriture. Les écarts ne viennent que des textes d'un modèle : sans modèle, zéro est attendu.
"""

PROJETS = [
    {},                                                     # l'atelier de savons de dossier/sample.py
    {"project_title": "Boulangerie de quartier à Tétouan", "city": "Tétouan", "sector": "agroalimentaire",
     "project_summary": "ouverture d'une boulangerie qui fabrique et vend du pain traditionnel et des viennoiseries", "need_problem": "le quartier n'a pas de boulangerie artisanale ouverte le soir",
     "offer": "pain rond (2 DH), pain complet (4 DH) et viennoiseries (5 DH)", "target_customers": "habitants du quartier, cafés et écoles voisines",
     "competitors": "deux boulangeries industrielles à un kilomètre", "competitive_advantage": "pain cuit sur place deux fois par jour", "sales_channels": "vente au comptoir et livraison aux cafés",
     "marketing_plan": "dégustations à l'ouverture et carte de fidélité", "market_notes": "relevé de passage fait par le porteur devant le local", "premises": "local loué de 60 m2",
     "risks": "hausse du prix de la farine et panne du four, couvertes par un stock et un contrat d'entretien", "start_date": "septembre 2027", "jobs_to_create": 4,
     "investment_items": [{"label": "Four et pétrin", "amount_mad": 210000}, {"label": "Aménagement du local", "amount_mad": 90000}], "working_capital_mad": 40000,
     "amount_requested_mad": 240000, "own_contribution_mad": 100000, "revenue_year1_mad": 900000, "cogs_pct": 45, "salaries_monthly_mad": 20000, "other_fixed_costs_year_mad": 110000},
    {"project_title": "Application de suivi des irrigations", "city": "Agadir", "sector": "numérique",
     "project_summary": "développement d'une application qui aide les exploitations à programmer leurs irrigations", "need_problem": "les petites exploitations irriguent sans mesure et gaspillent l'eau",
     "offer": "abonnement mensuel (150 DH) et pose de capteurs (1 200 DH)", "target_customers": "exploitations maraîchères et coopératives agricoles",
     "competitors": "des solutions importées, plus chères et sans assistance locale", "competitive_advantage": "capteurs simples et assistance en darija", "sales_channels": "démarchage des coopératives et site web",
     "marketing_plan": "démonstrations sur parcelle et partenariats avec des coopératives", "market_notes": "essai mené avec trois coopératives", "premises": "bureau partagé",
     "risks": "adoption lente par les exploitants, limitée par une période d'essai", "start_date": "janvier 2027", "jobs_to_create": 5,
     "investment_items": [{"label": "Développement logiciel", "amount_mad": 180000}, {"label": "Capteurs et matériel", "amount_mad": 120000}], "working_capital_mad": 60000,
     "amount_requested_mad": 260000, "own_contribution_mad": 100000, "revenue_year1_mad": 640000, "cogs_pct": 25, "salaries_monthly_mad": 22000, "other_fixed_costs_year_mad": 70000},
    {"project_title": "Unité de découpe de pièces métalliques", "city": "Casablanca", "sector": "industrie",
     "project_summary": "création d'une unité de découpe laser pour les ateliers et les fabricants de meubles", "need_problem": "les ateliers attendent plusieurs semaines leurs pièces découpées",
     "offer": "découpe à façon et petites séries", "target_customers": "ateliers de menuiserie métallique et fabricants de meubles", "competitors": "trois grands sous-traitants tournés vers les grosses séries",
     "competitive_advantage": "petites séries livrées en deux jours", "sales_channels": "visites d'ateliers et devis en ligne", "marketing_plan": "échantillons gratuits et présence dans un salon professionnel",
     "market_notes": "entretiens avec dix ateliers de la zone", "premises": "hangar loué dans une zone industrielle", "risks": "panne de la machine et retards de paiement, limités par un contrat d'entretien et des acomptes",
     "start_date": "juin 2027", "jobs_to_create": 8, "investment_items": [{"label": "Machine de découpe laser", "amount_mad": 1900000}, {"label": "Aménagement du hangar", "amount_mad": 400000}],
     "working_capital_mad": 200000, "amount_requested_mad": 1750000, "own_contribution_mad": 750000, "revenue_year1_mad": 3200000, "cogs_pct": 40, "salaries_monthly_mad": 60000,
     "other_fixed_costs_year_mad": 380000}]
CVS = [{"experiences": [{"period": "2018-2024", "title": "Responsable de production", "org": "Coopérative Essai", "missions": ["Pilotage d'une équipe", "Contrôle qualité"]}],
        "education": [{"year": "2016", "degree": "Licence en gestion", "school": "Université Test"}], "skills": ["Gestion d'équipe", "Contrôle qualité", "Achats"],
        "languages": [{"name": "Arabe", "level": "langue maternelle"}, {"name": "Français", "level": "courant"}], "achievements": ["Mise en place d'un suivi des lots"]},
       {"experiences": [{"period": "", "title": "Vendeur", "org": "", "missions": []}], "education": [], "skills": ["Vente"], "languages": []},
       None]                                                # rien de plus que la ligne « formation et expérience »


def _complet(r):
    return r


def _sans_apport(r):
    return {**r, "own_contribution_mad": 0, "amount_requested_mad": r["amount_requested_mad"] + r["own_contribution_mad"]}


def _apport_faible(r):
    besoin = r["amount_requested_mad"] + r["own_contribution_mad"]
    return {**r, "own_contribution_mad": round(besoin * .06), "amount_requested_mad": besoin - round(besoin * .06)}


def _trop_eleve(r):
    postes = [{**i, "amount_mad": i["amount_mad"] * 12} for i in r["investment_items"]]
    besoin = sum(i["amount_mad"] for i in postes) + r["working_capital_mad"]
    apport = r["own_contribution_mad"] * 12
    return {**r, "investment_items": postes, "own_contribution_mad": apport, "amount_requested_mad": besoin - apport}


def _textes_courts(r):
    out = {**r, "target_customers": "particuliers", "competitors": "quelques concurrents", "competitive_advantage": "qualité", "sales_channels": "boutique", "marketing_plan": "réseaux sociaux"}
    for k in ("market_notes", "risks", "interest_rate_pct", "revenue_growth_pct"):
        out.pop(k, None)
    return out


def _desequilibre(r):
    return {**r, "amount_requested_mad": r["amount_requested_mad"] - 30000}


PROFILS = [("complet", _complet), ("apport faible", _apport_faible), ("textes courts", _textes_courts), ("sans apport", _sans_apport), ("montant trop élevé", _trop_eleve), ("plan déséquilibré", _desequilibre)]


def programmes():
    """Ceux dont FundPilot rédige au moins un des trois documents (Tahfiz n'en demande aucun)."""
    return [p for p in KB["programs"] if set(DOCS) & {d["id"] for d in kbdocs.resolve(p, {"legal_status": "sarl"})}]


def dossiers(n):
    """n dossiers fictifs, toujours les mêmes : [(programme, nom du profil, Matiere)]."""
    os.environ.setdefault("FUNDPILOT_CV_PDF", "0")
    out, progs = [], programmes()
    for i in range(n):
        prog = progs[i % len(progs)]
        nom, varier = PROFILS[i % len(PROFILS)]
        fiche = varier({**copy.deepcopy(sample.SAMPLE_RECORD), **copy.deepcopy(PROJETS[(i + i // len(PROJETS)) % len(PROJETS)])})
        fiche.update(company_name="Projet Essai SARL", education_experience=fiche["education_experience"], cv=copy.deepcopy(CVS[i % len(CVS)]) or {})
        profil = {**sample.SAMPLE_PROFILE, "amount_needed_mdh": fiche["amount_requested_mad"] / 1e6}
        besoins = dpieces.needed(prog, profil)
        poses = {b["id"]: ("piece.pdf", b"%PDF-") for j, b in enumerate(besoins) if (i + j) % 3 == 0}
        ids = [d["id"] for d in kbdocs.resolve(prog, profil) if d["id"] in DOCS]
        construit = dag.build_all(dag.Dossier(ids, fiche), prog, copy.deepcopy(sample.SAMPLE_IDENTITY), profil, None, pieces=dpieces.for_documents(besoins, poses))
        out.append((prog, nom, Matiere(construit["contexte"], ids, [{**b, "provided": b["id"] in poses} for b in besoins])))
    return out


def mesurer(lot, mode, modele=None, dire=print):
    from rag.search import Retriever
    chercheur, refs, lignes = Retriever(use_dense=False), {s["id"]: s for s in KB["sources"]}, []
    for prog, nom, matiere in lot:
        r = Revue(matiere, chercheur, refs, mode, modele).executer()
        scores = r.resultat["scores"] if r.etat == TERMINEE else []
        lignes.append({"programme": prog.get("name_fr") or prog["name"], "profil": nom, "etat": r.etat, "scores": scores, "tours": r.tour, "appels": r.appels.n, "ecarts": r.ecarts, "repli": bool(r.bascule),
                       "raison": r.bascule or "", "duree": r.duree, "modele_s": r.appels.depense, "revises": len(r.resultat["changes"]) if r.resultat else 0,
                       "bloquants": sum(x["severite"] == "bloquant" for x in r.resultat["restants"]) if r.resultat else 0})
        dire(f"{prog['id']:<22} {nom:<20} {r.etat} tours={r.tour} appels={r.appels.n} ecarts={r.ecarts} repli={r.bascule or 'non'} " + " ".join(f"{s['avant']}->{s['apres']}" for s in scores))
    return lignes


REPLIS = {"delai": "délai dépassé", "budget": "budget épuisé", "erreur": "modèle indisponible", "reponse": "réponse illisible", "journal": "journal", "identite": "filtre d'identité", "injection": "consigne suspecte", "cle": "sans clé"}


def _fr(x, d=1):
    return f"{x:.{d}f}".replace(".", ",")


def tableau(lignes, mode, nom_modele=""):
    """La section Markdown de ce mode."""
    moy = lambda v: statistics.fmean(v) if v else 0.0
    tous = [s for x in lignes for s in x["scores"]]
    finies = [x for x in lignes if x["etat"] == TERMINEE]
    nom = "Avec modèle" if mode == MODELE else "Sans modèle (automatique)"
    conditions = [f"Lancé le {templates.date_fr(date.today())}, {len(lignes)} dossiers fictifs, {len({x['programme'] for x in lignes})} programmes, {len({x['profil'] for x in lignes})} profils.",
                  f"Modèle : {nom_modele}, {APPEL_S:.0f} s par appel, {TOTAL_S:.0f} s par dossier au plus, une relance." if mode == MODELE else "Aucun appel au modèle, aucun accès au réseau : le résultat est reproductible."]
    lig = [("Revues terminées", f"{len(finies)} sur {len(lignes)}"), ("Score moyen avant (sur 10)", _fr(moy([s["avant"] for s in tous]), 2)), ("Score moyen après (sur 10)", _fr(moy([s["apres"] for s in tous]), 2))]
    for d in DOCS:
        ss = [s for s in tous if s["document"] == d]
        if ss:
            lig.append((f"{NOMS[d]} ({len(ss)})", f"{_fr(moy([s['avant'] for s in ss]), 2)} → {_fr(moy([s['apres'] for s in ss]), 2)}"))
    lig += [("Tours par revue, en moyenne", _fr(moy([x["tours"] for x in lignes]))), ("Appels au modèle par revue, en moyenne", _fr(moy([x["appels"] for x in lignes]))),
            ("Textes révisés par revue, en moyenne", _fr(moy([x["revises"] for x in lignes]))), ("Écarts attrapés par le vérificateur, au total", str(sum(x["ecarts"] for x in lignes))),
            ("Points bloquants laissés à la personne, au total", str(sum(x["bloquants"] for x in lignes))),
            ("Taux de repli (modèle abandonné en cours de revue)", f"{_fr(100 * moy([x['repli'] for x in lignes]), 0)} %" if mode == MODELE else "sans objet"),
            ("Durée par revue, moyenne et maximum", f"{_fr(moy([x['duree'] for x in lignes]))} s, {_fr(max((x['duree'] for x in lignes), default=0))} s")]
    detail = [f"| {i} | {x['programme']} | {x['profil']} | " + " ; ".join(f"{s['avant']} → {s['apres']}" for s in x["scores"]) + f" | {x['tours']} | {x['appels']} | {x['ecarts']} | {REPLIS.get(x['raison'], 'non')} | {_fr(x['duree'])} s |"
              for i, x in enumerate(lignes, 1)]
    return "\n".join([f"## {nom}", "", *conditions, "", "| Mesure | Valeur |", "|---|---|", *(f"| {a} | {b} |" for a, b in lig), "",
                      "| n° | Programme | Profil | Notes avant → après (business plan ; prévisions ; CV s'il est demandé) | Tours | Appels | Écarts | Repli | Durée |", "|---|---|---|---|---|---|---|---|---|", *detail, ""])


def ranger(section, mode, chemin=SORTIE):
    """Remplace la section de ce mode et garde l'autre."""
    autres = {}
    if chemin.exists():
        for m in re.finditer(r"<!-- (modele|automatique) -->\n(.*?)<!-- fin -->\n?", chemin.read_text(encoding="utf-8"), re.S):
            autres[m[1]] = m[2]
    autres[mode] = section
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(ENTETE + "".join(f"\n<!-- {k} -->\n{autres[k]}<!-- fin -->\n" for k in (AUTOMATIQUE, MODELE) if k in autres), encoding="utf-8")


def verrou(a, cle):
    """Pourquoi ce lancement est refusé, ou ''. Un appel réel se demande explicitement, et jamais depuis un test."""
    if a.mode != MODELE:
        return "--reel ne vaut qu'avec --mode modele." if a.reel else ""
    if not a.reel:
        return "Le mode modèle appelle Gemini pour de vrai et consomme votre quota : ajoutez --reel pour le confirmer."
    if "unittest" in sys.modules or "pytest" in sys.modules:
        return "Refusé : aucun appel réel pendant les tests."
    return "" if cle else "Aucune clé Gemini n'est configurée."


def main(argv=None):
    ap = argparse.ArgumentParser(description="Mesure la revue du dossier sur des dossiers fictifs.")
    ap.add_argument("--dossiers", type=int, default=12)
    ap.add_argument("--mode", choices=[AUTOMATIQUE, MODELE], default=AUTOMATIQUE)
    ap.add_argument("--limite", type=int, default=5, help="nombre de dossiers au plus en mode modèle")
    ap.add_argument("--reel", action="store_true", help="autorise les vrais appels au modèle")
    ap.add_argument("--sortie", type=Path, default=SORTIE)
    a = ap.parse_args(argv)
    from rag import gemini
    cle = gemini.api_key() if a.mode == MODELE else None
    non = verrou(a, cle)
    if non:
        ap.error(non)
    n = max(1, min(a.dossiers, a.limite) if a.mode == MODELE else a.dossiers)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:                      # les mesures ne vont pas dans le vrai journal
        os.environ["FUNDPILOT_AUDIT_DB"] = tmp + "/journal.sqlite"
        lignes = mesurer(dossiers(n), a.mode, Gemini(cle) if cle else None)
    ranger(tableau(lignes, a.mode, gemini.MODEL), a.mode, a.sortie)
    print(f"Tableau rangé dans {a.sortie}")
    return lignes


if __name__ == "__main__":
    main()
