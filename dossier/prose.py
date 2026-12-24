"""Narrative sections of the documents. Each section is written from facts of the project record only.

`fallback` is deterministic French text (always available, also with no AI key). The drafter (agent.py) may replace it by a better
formulation written by the model from the SAME facts, and keeps it only if the checker accepts it."""
from . import fields as F
from .finance import fmt

SECTIONS = {
    "resume": {"title": "Résumé exécutif", "facts": ["project_title", "project_summary", "need_problem", "city", "jobs_to_create", "start_date"], "words": (70, 170)},
    "projet": {"title": "Le projet et son offre", "facts": ["project_summary", "offer", "need_problem", "premises", "start_date"], "words": (60, 170)},
    "marche": {"title": "Marché, clients et concurrence", "facts": ["target_customers", "market_notes", "competitors", "competitive_advantage", "city"], "words": (70, 180)},
    "strategie": {"title": "Stratégie commerciale et marketing", "facts": ["sales_channels", "marketing_plan", "offer", "target_customers"], "words": (50, 150)},
    "organisation": {"title": "Organisation et moyens humains", "facts": ["education_experience", "team_description", "premises", "jobs_to_create", "employees_current"], "words": (50, 150)},
    "risques": {"title": "Analyse des risques", "facts": ["risks", "competitors", "market_notes"], "words": (40, 140)},
}


def todo(label):
    return f"[À compléter : {label}]"


def _f(ctx, k):
    """Formal sentence(s) for a free-text field (built by formal.make_formal), or None."""
    v = (ctx.get("formal") or {}).get(k)
    return v.strip() if isinstance(v, str) and v.strip() else None


def fallback(section, rec, ctx):
    """Deterministic text assembled from the formal sentences. Never states anything the record does not hold;
    missing items are listed as 'À compléter'."""
    c, who = ctx["forecast"], ctx["promoter_name"]
    f = lambda k: _f(ctx, k)
    out = []
    if section == "resume":
        title, city = f("project_title"), (rec.get("city") or "").strip()
        out.append(f"{who} porte le projet « {title} »" + (f" à {city}." if city else ".") if title else todo("intitulé du projet"))
        out += [x for x in (f("project_summary"), f("need_problem")) if x]
        if c["uses_total"]:
            fin = f"Il nécessite un investissement total de {fmt(c['uses_total'])} MAD, financé par un apport personnel de {fmt(c['own'])} MAD"
            fin += f" et un crédit bancaire de {fmt(c['loan'])} MAD sur {c['months']} mois." if c["loan"] else "."
            out.append(fin)
        if rec.get("jobs_to_create") is not None:
            out.append(f"Il prévoit la création de {rec['jobs_to_create']} emploi(s)" + (f", avec un démarrage en {rec['start_date']}." if F.has(rec, "start_date") else "."))
    elif section == "projet":
        out.append(f("project_summary") or todo("description du projet"))
        out += [x for x in (f("offer"), f("need_problem"), f("premises")) if x]
    elif section == "marche":
        out.append(f("target_customers") or todo("clientèle cible"))
        if f("market_notes"):
            out.append(f("market_notes"))
        out.append(f("competitors") or todo("concurrents"))
        if f("competitive_advantage"):
            out.append(f("competitive_advantage"))
    elif section == "strategie":
        out.append(f("sales_channels") or todo("canaux de vente"))
        out.append(f("marketing_plan") or todo("actions marketing"))
    elif section == "organisation":
        if f("education_experience"):
            out.append(f("education_experience"))
        out.append(f("team_description") or f"Le projet est porté par {who}.")
        if f("premises"):
            out.append(f("premises"))
        if rec.get("jobs_to_create") is not None:
            out.append(f"Emplois à créer : {rec['jobs_to_create']}.")
    elif section == "risques":
        out.append(f("risks") or todo("principaux risques et mesures de maîtrise"))
    return " ".join(x for x in out if x)


def facts_for(section, rec, formal=None):
    """Facts handed to the model for a section: the formal sentences for free-text fields, the raw values for the rest."""
    formal = formal or {}
    return {k: (formal.get(k) or rec[k]) for k in SECTIONS[section]["facts"] if F.has(rec, k)}