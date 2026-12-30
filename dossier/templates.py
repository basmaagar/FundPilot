"""French Word templates of the documents FundPilot writes (Intelak and Damane Express first).

build(doc_id, ctx) -> Docx. ctx: record, forecast (finance.compute), program (KB entry), identity (verified CIN data),
promoter_name, narr (drafted sections, or {}), today. Every document carries a status box that says it was prepared with
FundPilot, which figures are assumptions, and what is still to complete."""
import re
from datetime import date

from . import fields as F
from . import formal, programs, prose, support
from .docx_writer import Docx
from .finance import fmt

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
LEGAL = {"sarl": "SARL", "sa": "société anonyme", "auto_entrepreneur": "auto-entrepreneur", "personne_physique": "personne physique (entreprise individuelle)", "cooperative": "coopérative",
         "association": "association", "none_yet": "entreprise en cours de création", "other": "autre forme juridique"}
SEX = {"M": "Masculin", "F": "Féminin"}


def mad(x):
    return fmt(x) + " MAD"


def date_fr(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def birth_fr(iso):
    try:
        y, m, d = (int(x) for x in str(iso).split("-"))
        return date_fr(date(y, m, d))
    except (ValueError, TypeError):
        return str(iso or "")


def legal_of(ctx):
    """Legal form: from the programme answers (profile) if given, else the record."""
    return LEGAL.get(ctx["profile"].get("legal_status"), "") or str(ctx["record"].get("legal_form") or "").strip()


def sector_of(ctx):
    return str(ctx["profile"].get("sector") or ctx["record"].get("sector") or "").replace("_", " ").strip()


def known(ctx, k):
    """Is this field known, from the record or (legal form, sector) from the programme answers?"""
    return F.has(ctx["record"], k) or (k == "legal_form" and bool(legal_of(ctx))) or (k == "sector" and bool(sector_of(ctx)))


SIGN_LINE = "…………………………………"


def fv(ctx, k, label=None):
    """A free-text field as formal sentence(s) (see formal.py), or an 'À compléter' mark."""
    v = (ctx.get("formal") or {}).get(k)
    return v if isinstance(v, str) and v.strip() else prose.todo(label or F.BY_KEY[k]["label"].lower())


def val(rec, k, label=None):
    v = rec.get(k)
    return (v.strip() if isinstance(v, str) else str(v)) if F.has(rec, k) else prose.todo(label or F.BY_KEY[k]["label"].lower())


def section(ctx, key):
    return ctx["narr"].get(key) or prose.fallback(key, ctx["record"], ctx)


def head(ctx, title, subtitle=None):
    prog = ctx["program"]["name"]
    d = Docx(title, header_text=f"{title} - {ctx['company']} - préparé avec FundPilot")
    d.title(title, subtitle or f"{ctx['company']} - dossier de financement {prog}")
    d.kv_table([("Porteur de projet", ctx["promoter_name"]), ("Programme visé", f"{ctx['program']['name']} ({re.split(r'[ ]*[(,]', ctx['program']['institution'])[0]})"),
                ("Date d'établissement", date_fr(ctx["today"]))], size=19)
    return d


def status_box(d, ctx, doc_id, extra=None):
    rec, fc = ctx["record"], ctx["forecast"]
    adv = programs.TERMS.get(ctx["program"]["id"], {}).get("advice")
    extra = (extra or []) + ([adv] if adv and doc_id in ("business_plan", "market_study", "feasibility_study") else [])
    lines = ["Document préparé avec FundPilot à partir des informations fournies par le porteur de projet. À relire, corriger et valider avant tout dépôt."]
    miss = [F.BY_KEY[k]["label"] for k in F.NEEDED.get(doc_id, []) if not known(ctx, k)]
    if miss:
        lines.append("Informations encore à compléter : " + ", ".join(miss) + ".")
    if doc_id in ("business_plan", "financial_forecasts", "financing_plan", "feasibility_study") and fc["assumed_defaults"]:
        lines.append("Hypothèses par défaut utilisées (à confirmer) : " + ", ".join(F.ASSUMED_LABEL[k] for k in sorted(fc["assumed_defaults"])) + ".")
    lines += extra or []
    d.callout("\n".join(lines), title="Statut du document")


def money_table(d, rows, widths=(0.7, 0.3), header=("Poste", "Montant (MAD)"), total=True):
    body = [list(header)] + [[a, fmt(b)] for a, b in rows]
    d.table(body, widths=list(widths), align=["left", "right"], bold_last=total)


# ------------------------------------------------------------------------------------------------------------ documents
def cv_promoters(ctx):
    """The CV is its own designed document (no photo, no ID number): see dossier/cv.py."""
    from . import cv
    return cv.to_docx(ctx)


def business_plan(ctx):
    rec, fc, idt = ctx["record"], ctx["forecast"], ctx["identity"]
    d = head(ctx, "Business plan", fv(ctx, "project_title", "intitulé du projet"))
    status_box(d, ctx, "business_plan")
    d.h("1. Résumé exécutif")
    d.p(section(ctx, "resume"))
    d.kv_table([("Investissement total", mad(fc["uses_total"])), ("Crédit demandé", mad(fc["loan"])), ("Apport personnel", mad(fc["own"])),
                ("Chiffre d'affaires année 1", mad(fc["rows"][0]["revenue"])), ("Résultat net année 3", mad(fc["rows"][2]["net_income"])),
                ("Emplois créés", str(rec.get("jobs_to_create", prose.todo("emplois"))))])
    d.h("2. Le porteur de projet")
    d.kv_table([("Nom et prénom", ctx["promoter_name"]), ("Date de naissance", birth_fr(idt.get("birth_date"))), ("Adresse", idt.get("address", "")),
                ("Contact", f"{val(rec, 'phone')} - {val(rec, 'email')}")])
    d.p(section(ctx, "organisation"))
    d.h("3. L'entreprise")
    legal = legal_of(ctx)
    d.kv_table([("Dénomination", val(rec, "company_name")), ("Forme juridique", legal or prose.todo("forme juridique")), ("Ville d'implantation", val(rec, "city")),
                ("Registre de commerce", rec.get("rc_number") or "en cours / non communiqué"), ("ICE", rec.get("ice") or "en cours / non communiqué")])
    d.h("4. Le projet, les produits et services")
    d.p(section(ctx, "projet"))
    d.h("5. Marché, clients et concurrence")
    d.p(section(ctx, "marche"))
    d.h("6. Stratégie commerciale et marketing")
    d.p(section(ctx, "strategie"))
    d.h("7. Plan d'investissement")
    items = rec.get("investment_items") or []
    money_table(d, [(i["label"], i["amount_mad"]) for i in items] + ([("Besoin en fonds de roulement", fc["working_capital"])] if fc["working_capital"] else []) + [("Total des besoins", fc["uses_total"])])
    d.h("8. Plan de financement")
    money_table(d, [("Apport personnel", fc["own"]), ("Crédit bancaire", fc["loan"])] + ([("Autres financements", fc["other"])] if fc["other"] else []) + [("Total des ressources", fc["sources_total"])])
    d.p(f"Le crédit de {mad(fc['loan'])} est remboursable sur {fc['months']} mois au taux annuel de {fmt(fc['rate_pct'], 2)} %, soit une mensualité d'environ {mad(fc['monthly_payment'])} (simulation)." if fc["loan"] else prose.todo("crédit demandé"))
    if ctx["narr"].get("financement"):                      # written by revue/ only
        d.p(ctx["narr"]["financement"])
    d.h("9. Prévisions financières")
    d.table([["Année"] + [str(r["year"]) for r in fc["rows"]],
             ["Chiffre d'affaires"] + [fmt(r["revenue"]) for r in fc["rows"]], ["Marge brute"] + [fmt(r["gross_margin"]) for r in fc["rows"]],
             ["Excédent brut d'exploitation"] + [fmt(r["ebitda"]) for r in fc["rows"]], ["Résultat net"] + [fmt(r["net_income"]) for r in fc["rows"]],
             ["Trésorerie fin d'année"] + [fmt(r["cash_end"]) for r in fc["rows"]]],
            widths=[0.27] + [0.146] * 5, align=["left"] + ["right"] * 5, size=17)
    d.p("Montants en dirhams. Le détail et les hypothèses figurent dans le document « Prévisions financières ».", italic=True, size=18)
    d.h("10. Risques")
    d.p(section(ctx, "risques"))
    d.h("11. Calendrier et impact")
    d.p(f"Démarrage prévu : {val(rec, 'start_date')}. Emplois à créer : {rec.get('jobs_to_create', prose.todo('emplois'))}.")
    if ctx["narr"].get("pieces"):
        d.h("12. Pièces à joindre")
        d.p(ctx["narr"]["pieces"])
    return d


def financial_forecasts(ctx):
    rec, fc = ctx["record"], ctx["forecast"]
    d = head(ctx, "Prévisions financières", f"{ctx['company']} - horizon 5 ans")
    status_box(d, ctx, "financial_forecasts")
    d.h("1. Hypothèses")
    a = fc["assumptions"]
    mark = lambda k: " (par défaut, à confirmer)" if k in fc["assumed_defaults"] else ""
    d.kv_table([("Chiffre d'affaires année 1", mad(rec.get("revenue_year1_mad", 0))), ("Croissance annuelle du CA", f"{fmt(a['revenue_growth_pct'], 1)} %{mark('revenue_growth_pct')}"),
                ("Coût des ventes", f"{fmt(rec.get('cogs_pct', 0), 1)} % du CA"), ("Salaires et charges (mensuel)", mad(rec.get("salaries_monthly_mad", 0))),
                ("Hausse annuelle des salaires", f"{fmt(a['salary_growth_pct'], 1)} %{mark('salary_growth_pct')}"), ("Autres charges fixes (année 1)", mad(rec.get("other_fixed_costs_year_mad", 0))),
                ("Hausse annuelle des charges fixes", f"{fmt(a['fixed_costs_growth_pct'], 1)} %{mark('fixed_costs_growth_pct')}"),
                ("Amortissement des investissements", f"linéaire sur {a['depreciation_years']} ans{mark('depreciation_years')}"),
                ("Impôt sur les sociétés", f"{fmt(a['tax_rate_pct'], 0)} % du résultat positif{mark('tax_rate_pct')}")])
    d.h("2. Compte de résultat prévisionnel (MAD)")
    cols = ["Année"] + [str(r["year"]) for r in fc["rows"]]
    line = lambda lab, k: [lab] + [fmt(r[k]) for r in fc["rows"]]
    d.table([cols, line("Chiffre d'affaires", "revenue"), line("Coût des ventes", "cogs"), line("Marge brute", "gross_margin"), line("Salaires et charges", "salaries"),
             line("Autres charges fixes", "fixed_costs"), line("Excédent brut d'exploitation", "ebitda"), line("Amortissements", "depreciation"),
             line("Charges d'intérêts", "interest"), line("Résultat avant impôt", "ebt"), line("Impôt", "tax"), line("Résultat net", "net_income")],
            widths=[0.27] + [0.146] * 5, align=["left"] + ["right"] * 5, size=17, bold_last=True, total_rows=(3, 6))
    d.h("3. Remboursement du crédit et trésorerie (MAD)")
    d.table([cols, line("Capital remboursé", "principal"), line("Intérêts payés", "interest"), line("Service de la dette", "debt_service"),
             line("Capital restant dû en fin d'année", "loan_balance"), line("Flux de trésorerie après dette", "cash_flow"), line("Trésorerie fin d'année", "cash_end")],
            widths=[0.27] + [0.146] * 5, align=["left"] + ["right"] * 5, size=17, bold_last=True)
    d.h("4. Plan de trésorerie de l'année 1 (MAD)")
    m = fc["monthly"]
    for part in (m[:6], m[6:]):
        hdr = ["Mois"] + [f"M{x['month']}" for x in part]
        ln = lambda lab, k: [lab] + [fmt(x[k]) for x in part]
        d.table([hdr, ln("Encaissements", "revenue"), ln("Charges d'exploitation", "costs"), ln("Remboursement du crédit", "debt_service"), ln("Flux du mois", "net"), ln("Trésorerie fin de mois", "cash_end")],
                widths=[0.28] + [0.12] * 6, align=["left"] + ["right"] * 6, size=17, bold_last=True)
    d.p("Hypothèse : ventes et charges réparties régulièrement sur 12 mois (pas de saisonnalité ni de délais de paiement). À ajuster selon l'activité.", italic=True, size=18)
    d.h("5. Indicateurs")
    be, pb = fc["breakeven_revenue_year1"], fc["payback_year"]
    d.kv_table([("Mensualité du crédit (simulation)", mad(fc["monthly_payment"])),
                ("Couverture de la dette (année 1)", (fmt(fc["rows"][0]["dscr"], 2) if fc["rows"][0]["dscr"] is not None else "-")),
                ("Seuil de rentabilité (année 1)", mad(be) if be else "-"),
                ("Marge nette année 1", (fmt(fc["rows"][0]["net_margin_pct"], 1) + " %") if fc["rows"][0]["net_margin_pct"] is not None else "-"),
                ("Récupération de l'investissement", f"année {pb}" if pb else "au-delà de 5 ans")])
    d.p("La couverture de la dette est le rapport entre (excédent brut d'exploitation - impôt) et le service de la dette (capital + intérêts). Un ratio inférieur à 1 signifie que l'activité ne couvre pas la dette ; 1,2 est un repère courant des banques (pas un seuil fixé par Tamwilcom).", italic=True, size=18)
    d.h("6. Points d'attention")
    shown = [f for f in fc["flags"] if f[1] != "info"]
    d.bullets([f[2] for f in shown]) if shown else d.p("Aucun point bloquant relevé par le calcul.")
    d.h("7. Simplifications retenues")
    d.bullets(["Montants hors taxe sur la valeur ajoutée.", "Pas de variation du besoin en fonds de roulement après le démarrage.",
               "Impôt nul les années de perte, sans report des déficits (hypothèse prudente).", "Crédit remboursé par mensualités constantes, débloqué au démarrage.", "Plan de trésorerie de l'année 1 établi avec des flux réguliers."])
    if ctx["narr"].get("commentaire"):
        d.h("8. Lecture des prévisions")
        d.p(ctx["narr"]["commentaire"])
    return d


def financing_plan(ctx):
    rec, fc = ctx["record"], ctx["forecast"]
    d = head(ctx, "Plan de financement", f"{ctx['company']} - emplois et ressources")
    status_box(d, ctx, "financing_plan")
    items = rec.get("investment_items") or []
    d.h("1. Emplois (besoins)")
    money_table(d, [(i["label"], i["amount_mad"]) for i in items] + ([("Besoin en fonds de roulement", fc["working_capital"])] if fc["working_capital"] else []) + [("Total des emplois", fc["uses_total"])])
    d.h("2. Ressources")
    money_table(d, [("Apport personnel", fc["own"]), ("Crédit bancaire sollicité", fc["loan"])] + ([("Autres financements", fc["other"])] if fc["other"] else []) + [("Total des ressources", fc["sources_total"])])
    if abs(fc["gap"]) > 1:
        d.callout(f"Le plan n'est pas équilibré : écart de {mad(fc['gap'])} entre les emplois et les ressources.", fill="FDE9E7", title="À corriger")
    d.h("3. Structure du financement")
    d.kv_table([("Part de l'apport personnel", f"{fmt(fc['own_share_pct'], 1)} %" if fc["own_share_pct"] is not None else "-"),
                ("Part du crédit", f"{fmt(fc['loan_share_pct'], 1)} %" if fc["loan_share_pct"] is not None else "-")])
    d.h("4. Conditions du crédit sollicité")
    interest = fc["monthly_payment"] * fc["months"] - fc["loan"] if fc["loan"] else 0
    d.kv_table([("Montant", mad(fc["loan"])), ("Durée", f"{fc['months']} mois"), ("Taux annuel", f"{fmt(fc['rate_pct'], 2)} %" + (" (par défaut, à confirmer)" if "interest_rate_pct" in fc["assumed_defaults"] else "")),
                ("Mensualité estimée (simulation)", mad(fc["monthly_payment"])), ("Coût total des intérêts", mad(interest))])
    d.h("Pièces justificatives à joindre")
    d.bullets([f"Facture pro forma : {i['label']} ({mad(i['amount_mad'])})" for i in items] + ["Contrat de bail ou promesse de bail du local (si un local est loué)", "Justificatif de l'apport personnel (relevé bancaire)"])
    pcs = ctx.get("pieces") or []
    if pcs:
        d.h("Index des pièces jointes")
        d.table([["Pièce", "État", "Fichier"]] + [[x["label"], "jointe" if x["provided"] else ("à fournir (obligatoire)" if x["required"] else "à fournir"), x["file"] or "-"] for x in pcs],
                widths=[0.55, 0.18, 0.27], size=17)
        got = sum(1 for x in pcs if x["provided"])
        d.p(f"{got} pièce(s) sur {len(pcs)} sont jointes à ce dossier. Les autres restent à réunir avant le dépôt ; elles n'empêchent pas de préparer le dossier.")
    sup = ctx["support"]
    if sup["rows"]:
        d.h("5. " + sup["title"])
        d.kv_table(sup["rows"])
        for lvl, txt in sup["checks"]:
            if lvl != "info":
                d.callout(txt, fill="FDE9E7", title="À vérifier")
        for n in sup["notes"]:
            d.p(n, size=20)
        d.p("Conditions publiées par des banques, la presse ou l'opérateur, non confirmées dans tous les cas : à confirmer auprès de l'établissement ou de l'opérateur avant le dépôt.", italic=True, size=18)
    return d


def feasibility_study(ctx):
    rec, fc = ctx["record"], ctx["forecast"]
    d = head(ctx, "Étude de faisabilité", fv(ctx, "project_title", "intitulé du projet"))
    status_box(d, ctx, "feasibility_study")
    d.h("1. Faisabilité commerciale")
    d.p(section(ctx, "marche"))
    d.h("2. Faisabilité technique et organisationnelle")
    d.p(section(ctx, "organisation"))
    d.p(f"Calendrier : démarrage prévu en {val(rec, 'start_date')}.")
    d.h("3. Faisabilité financière")
    r1 = fc["rows"][0]
    d.kv_table([("Investissement total", mad(fc["uses_total"])), ("Résultat net année 1", mad(r1["net_income"])), ("Résultat net année 3", mad(fc["rows"][2]["net_income"])),
                ("Couverture de la dette (année 1)", fmt(r1["dscr"], 2) if r1["dscr"] is not None else "-"),
                ("Récupération de l'investissement", f"année {fc['payback_year']}" if fc["payback_year"] else "au-delà de 5 ans")])
    shown = [f[2] for f in fc["flags"] if f[1] != "info"]
    d.bullets(shown) if shown else d.p("Le calcul ne relève pas de point bloquant.")
    d.h("4. Faisabilité juridique et réglementaire")
    d.p("Les autorisations, licences ou normes propres à l'activité restent à confirmer auprès des autorités compétentes avant le démarrage.")
    d.h("5. Risques")
    d.p(section(ctx, "risques"))
    d.h("6. Conclusion")
    errs = [f for f in fc["flags"] if f[1] == "error"]
    d.p("Au vu des informations fournies, le projet est présenté comme faisable sous réserve de lever les points ci-dessus." if not errs else
        "Le projet ne peut pas encore être présenté comme faisable : les points signalés en erreur doivent d'abord être corrigés.")
    return d


def opportunity_note(ctx):
    rec, fc = ctx["record"], ctx["forecast"]
    d = head(ctx, "Note d'opportunité", fv(ctx, "project_title", "intitulé du projet"))
    status_box(d, ctx, "opportunity_note")
    d.h("Contexte et besoin")
    d.p(fv(ctx, "need_problem"))
    d.h("La solution")
    d.p(fv(ctx, "project_summary"))
    d.h("Ce qui nous distingue")
    d.p(fv(ctx, "competitive_advantage"))
    d.h("Le financement sollicité")
    d.p(f"Un crédit bancaire de {mad(fc['loan'])} garanti dans le cadre du programme {ctx['program']['name']}, pour un investissement total de {mad(fc['uses_total'])}." if fc["loan"] else prose.todo("montant du crédit"))
    d.h("Impact")
    d.p(f"Création de {rec['jobs_to_create']} emploi(s)." if F.has(rec, "jobs_to_create") else prose.todo("emplois créés"))
    return d


def market_study(ctx):
    rec = ctx["record"]
    d = head(ctx, "Étude de marché", fv(ctx, "project_title", "intitulé du projet"))
    status_box(d, ctx, "market_study", ["Étude fondée sur les déclarations du porteur : elle ne contient pas de données chiffrées de marché que vous n'avez pas fournies. Ajoutez vos sources (statistiques, enquêtes) pour la renforcer."])
    d.h("1. Clientèle cible")
    d.p(fv(ctx, "target_customers"))
    d.h("2. Le marché")
    d.p(fv(ctx, "market_notes") if F.has(rec, "market_notes") else "Aucune donnée chiffrée sur la taille du marché n'a été fournie : une enquête de terrain auprès de clients potentiels est recommandée avant le dépôt.")
    d.h("3. Concurrence")
    d.p(fv(ctx, "competitors"))
    d.h("4. Positionnement et avantage concurrentiel")
    d.p(fv(ctx, "competitive_advantage"))
    d.h("5. Canaux de vente et actions marketing")
    d.p(fv(ctx, "sales_channels"))
    d.p(fv(ctx, "marketing_plan"))
    d.h("6. Zone d'implantation")
    d.p(val(rec, "city"))
    return d


def company_presentation(ctx):
    rec, fc = ctx["record"], ctx["forecast"]
    d = head(ctx, "Présentation de l'entreprise", ctx["company"])
    status_box(d, ctx, "company_presentation")
    d.h("Fiche d'identité")
    legal = legal_of(ctx)
    d.kv_table([("Dénomination", val(rec, "company_name")), ("Forme juridique", legal or prose.todo("forme juridique")), ("Registre de commerce", rec.get("rc_number") or "non communiqué"),
                ("ICE", rec.get("ice") or "non communiqué"), ("Siège", val(rec, "city")), ("Effectif actuel", str(rec.get("employees_current", "non communiqué"))),
                ("Dirigeant", ctx["promoter_name"])])
    d.h("Historique")
    d.p(fv(ctx, "company_history", "historique de l'entreprise"))
    d.h("Activité et projet de développement")
    d.p(fv(ctx, "project_summary"))
    ca = ctx["profile"].get("annual_turnover_mdh")
    if ca is not None:
        d.h("Chiffres clés")
        d.kv_table([("Chiffre d'affaires annuel", f"{fmt(ca * 1_000_000)} MAD"), ("Ancienneté", f"{ctx['profile'].get('company_age_years', '?')} an(s)")])
    return d


BUILDERS = {"cv_promoters": cv_promoters, "business_plan": business_plan, "financial_forecasts": financial_forecasts, "financing_plan": financing_plan,
            "feasibility_study": feasibility_study, "opportunity_note": opportunity_note, "market_study": market_study, "company_presentation": company_presentation}
FILENAMES = {"cv_promoters": "CV_porteur_de_projet", "business_plan": "Business_plan", "financial_forecasts": "Previsions_financieres", "financing_plan": "Plan_de_financement",
             "feasibility_study": "Etude_de_faisabilite", "opportunity_note": "Note_d_opportunite", "market_study": "Etude_de_marche", "company_presentation": "Presentation_entreprise"}

# les mêmes noms, tels qu'on les lit à l'écran
_ACCENTS = {"Previsions": "Prévisions", "financieres": "financières", "Etude": "Étude", "faisabilite": "faisabilité", "opportunite": "opportunité", "marche": "marché", "Presentation": "Présentation",
            "Declaration": "Déclaration", "credit": "crédit"}


def display_name(doc_id):
    s = " ".join(_ACCENTS.get(w, w) for w in FILENAMES[doc_id].split("_"))
    return s.replace(" d ", " d'").replace(" l ", " l'")


def make_context(record, program, identity, profile, narr=None, today=None, formal_texts=None):
    from .finance import compute
    idt = identity.get("data", identity) if isinstance(identity, dict) else {}
    name = f"{(idt.get('first_name') or '').title()} {(idt.get('last_name') or '').upper()}".strip() or "Le porteur de projet"
    company = (record.get("company_name") or "").strip() or "Projet en cours de création"
    ctx = {"record": record, "forecast": compute(record), "program": program, "identity": idt, "profile": profile or {}, "promoter_name": name,
            "company": company, "narr": narr or {}, "today": today or date.today(),
            "formal": formal_texts if formal_texts is not None else formal.make_formal(record)[0]}
    ctx["support"] = support.estimate(program, ctx)
    return ctx


def build(doc_id, ctx):
    return BUILDERS[doc_id](ctx)


# documents that only some programs ask for (imported last: templates_programs uses the helpers above)
from . import templates_programs as _tp  # noqa: E402

BUILDERS.update(_tp.BUILDERS)
FILENAMES.update(_tp.FILENAMES)