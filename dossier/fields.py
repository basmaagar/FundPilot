"""What a dossier needs to know: the project data record, its questions (in French) and which document needs which field.

One record (a plain dict, JSON-serialisable) is filled either by extraction from an uploaded business plan or by the
interview; the dossier agent then asks only for what the chosen documents still miss.
Amounts are in MAD (dirhams), not MDH."""
import re

# key, group, kind, label_fr, question_fr, optional
F = [
    # promoter (name, CIN, birth date, address, sex come from the verified CIN, never from the user's typing)
    ("phone", "promoter", "text", "Téléphone", "Quel est votre numéro de téléphone ?", False),
    ("email", "promoter", "text", "Adresse e-mail", "Quelle est votre adresse e-mail ?", False),
    ("education_experience", "promoter", "text", "Formation et expérience",
     "Quel est votre parcours : formation, expériences professionnelles (postes, durées) ?", False),
    ("team_description", "promoter", "text", "Équipe", "Qui compose l'équipe (noms, rôles, expérience) ? Dites 'seul' si vous êtes seul.", True),
    # company
    ("company_name", "company", "text", "Nom de l'entreprise", "Quel est le nom (ou le nom prévu) de l'entreprise ?", False),
    ("city", "company", "text", "Ville d'implantation", "Dans quelle ville le projet est-il implanté ?", False),
    ("legal_form", "company", "text", "Forme juridique", "Quelle est la forme juridique de l'entreprise (SARL, SARL AU, SA, auto-entrepreneur, coopérative, en cours de création...) ?", False),
    ("sector", "company", "text", "Secteur d'activité", "Dans quel secteur d'activité le projet se situe-t-il (agroalimentaire, artisanat, numérique, services...) ?", False),
    ("rc_number", "company", "text", "N° du registre de commerce", "Quel est le numéro de registre de commerce (si déjà immatriculée) ?", True),
    ("ice", "company", "text", "ICE", "Quel est l'ICE de l'entreprise (si déjà attribué) ?", True),
    ("employees_current", "company", "int", "Effectif actuel", "Combien de personnes l'entreprise emploie-t-elle aujourd'hui ?", True),
    ("company_history", "company", "text", "Historique de l'entreprise", "Présentez brièvement l'historique de l'entreprise (création, activité, évolution).", False),
    # project
    ("project_title", "project", "text", "Intitulé du projet", "Quel est l'intitulé du projet, en une phrase ?", False),
    ("project_summary", "project", "text", "Description du projet", "En quelques phrases, en quoi consiste le projet ?", False),
    ("need_problem", "project", "text", "Besoin adressé", "Quel besoin ou quel problème du marché le projet résout-il ?", False),
    ("offer", "project", "text", "Produits et services", "Quels produits ou services proposez-vous (avec les prix si possible) ?", False),
    ("target_customers", "project", "text", "Clientèle visée", "Qui sont vos clients cibles (particuliers, entreprises, zone géographique) ?", False),
    ("competitors", "project", "text", "Concurrence", "Qui sont vos principaux concurrents et comment vous distinguez-vous d'eux ?", False),
    ("competitive_advantage", "project", "text", "Avantage concurrentiel", "Quel est votre principal avantage par rapport à la concurrence ?", False),
    ("sales_channels", "project", "text", "Canaux de vente", "Comment vendrez-vous (boutique, en ligne, démarchage, revendeurs...) ?", False),
    ("marketing_plan", "project", "text", "Actions marketing", "Quelles actions de communication et de promotion prévoyez-vous ?", False),
    ("market_notes", "project", "text", "Informations sur le marché", "Que savez-vous du marché (taille, croissance, sources, enquêtes menées) ?", True),
    ("premises", "project", "text", "Local", "De quel local disposez-vous (propriété ou location, surface, adresse) ?", False),
    ("jobs_to_create", "project", "int", "Emplois à créer", "Combien d'emplois le projet créera-t-il ?", False),
    ("start_date", "project", "text", "Démarrage", "Quand le projet démarre-t-il (mois et année) ?", False),
    ("risks", "project", "text", "Risques", "Quels sont les principaux risques du projet et comment les limitez-vous ?", True),
    ("traction", "project", "text", "Preuves de traction", "Quelles preuves de traction avez-vous (prototype ou MVP réalisé, premiers clients, utilisateurs, lettres d'intention) ?", False),
    ("esg_practices", "project", "text", "Pratiques ESG", "Quelles pratiques environnementales, sociales et de gouvernance appliquez-vous ou prévoyez-vous (énergie, déchets, conditions de travail, transparence) ?", False),
    # investment and financing
    ("investment_items", "investment", "items", "Investissements",
     "Quels investissements prévoyez-vous ? Donnez une ligne par poste avec le montant en dirhams (ex. « Machine de découpe : 120 000 »).", False),
    ("working_capital_mad", "investment", "number", "Besoin en fonds de roulement", "Quel besoin en fonds de roulement (stock, trésorerie de départ) en dirhams ? (0 si aucun)", False),
    ("amount_requested_mad", "financing", "number", "Crédit demandé", "Quel montant de crédit bancaire demandez-vous (en dirhams) ?", False),
    ("own_contribution_mad", "financing", "number", "Apport personnel", "Quel est votre apport personnel (en dirhams) ?", False),
    ("other_funding_mad", "financing", "number", "Autres financements", "Avez-vous d'autres financements (prêt d'honneur, subvention) ? Montant en dirhams, 0 sinon.", True),
    ("loan_duration_months", "financing", "int", "Durée du crédit (mois)", "Sur quelle durée souhaitez-vous rembourser le crédit (en mois) ?", False),
    ("interest_rate_pct", "financing", "pct", "Taux d'intérêt annuel (%)", "Quel taux d'intérêt annuel la banque vous a-t-elle proposé (en %) ? Dites « je ne sais pas » pour utiliser 5 %.", True),
    # forecast
    ("revenue_year1_mad", "forecast", "number", "Chiffre d'affaires de l'année 1", "Quel chiffre d'affaires prévoyez-vous la première année (en dirhams) ?", False),
    ("revenue_growth_pct", "forecast", "pct", "Croissance annuelle du CA (%)", "Quelle croissance annuelle du chiffre d'affaires attendez-vous (en %) ? Dites « je ne sais pas » pour utiliser 10 %.", True),
    ("cogs_pct", "forecast", "pct", "Coût des ventes (% du CA)", "Quel pourcentage du chiffre d'affaires représentent les achats de marchandises ou matières (en %) ?", False),
    ("salaries_monthly_mad", "forecast", "number", "Salaires mensuels", "Quel total de salaires et charges par mois, vous compris (en dirhams) ?", False),
    ("other_fixed_costs_year_mad", "forecast", "number", "Autres charges fixes annuelles", "Quelles autres charges fixes par an (loyer, énergie, assurances, abonnements) en dirhams ?", False),
]
KEYS = [f[0] for f in F]
BY_KEY = {f[0]: {"key": f[0], "group": f[1], "kind": f[2], "label": f[3], "question": f[4], "optional": f[5]} for f in F}
DEFAULTS = {"interest_rate_pct": 5.0, "revenue_growth_pct": 10.0, "other_funding_mad": 0.0, "tax_rate_pct": 20.0,
            "salary_growth_pct": 3.0, "fixed_costs_growth_pct": 2.0, "depreciation_years": 5}
ASSUMED_LABEL = {"interest_rate_pct": "taux d'intérêt annuel (5 %)", "revenue_growth_pct": "croissance annuelle du chiffre d'affaires (10 %)",
                 "tax_rate_pct": "taux d'impôt sur les sociétés (20 %)", "salary_growth_pct": "hausse annuelle des salaires (3 %)",
                 "fixed_costs_growth_pct": "hausse annuelle des charges fixes (2 %)", "depreciation_years": "durée d'amortissement des investissements (5 ans)"}
ASSUMED = {"interest_rate_pct", "revenue_growth_pct", "tax_rate_pct", "salary_growth_pct", "fixed_costs_growth_pct", "depreciation_years"}

FINANCE = ["investment_items", "working_capital_mad", "amount_requested_mad", "own_contribution_mad", "loan_duration_months",
           "revenue_year1_mad", "cogs_pct", "salaries_monthly_mad", "other_fixed_costs_year_mad"]
STORY = ["project_title", "project_summary", "need_problem", "offer", "target_customers", "competitors", "competitive_advantage",
         "sales_channels", "city"]
NEEDED = {
    "business_plan": ["legal_form", "company_name", "education_experience", "premises", "jobs_to_create", "start_date", "marketing_plan"] + STORY + FINANCE,
    "financial_forecasts": FINANCE,
    "financing_plan": ["investment_items", "working_capital_mad", "amount_requested_mad", "own_contribution_mad", "loan_duration_months"],
    "feasibility_study": ["project_summary", "need_problem", "offer", "target_customers", "competitors", "premises", "start_date",
                          "marketing_plan", "jobs_to_create"] + FINANCE,
    "opportunity_note": ["project_title", "project_summary", "need_problem", "competitive_advantage", "amount_requested_mad", "jobs_to_create"],
    "market_study": ["target_customers", "competitors", "market_notes", "sales_channels", "marketing_plan", "city"],
    "company_presentation": ["legal_form", "company_name", "company_history", "project_summary", "city", "employees_current"],
    "cv_promoters": ["education_experience", "phone", "email"],
    # documents specific to some programs (see templates_programs.py)
    "project_sheet": ["legal_form", "sector", "company_name", "project_title", "project_summary", "city", "start_date", "jobs_to_create", "investment_items",
                      "amount_requested_mad", "own_contribution_mad", "phone", "email"],
    "sworn_declaration": [],
    "programme_budget": ["investment_items", "working_capital_mad", "own_contribution_mad"],
    "project_presentation_traction": ["project_title", "project_summary", "need_problem", "offer", "competitive_advantage", "target_customers", "traction", "jobs_to_create"],
    "esg_note": ["esg_practices", "jobs_to_create"],
    "credit_request_form": ["legal_form", "company_name", "amount_requested_mad", "loan_duration_months", "working_capital_mad", "phone", "email"],
    "investment_declaration_form": ["legal_form", "company_name", "city", "project_summary", "investment_items", "own_contribution_mad", "jobs_to_create", "start_date", "phone", "email"],
    "tech_start_annex_1": ["legal_form", "company_name", "company_history", "team_description", "education_experience", "city", "phone", "email"],
    "tech_start_annex_2": ["need_problem", "project_summary", "offer", "competitive_advantage", "target_customers", "market_notes", "traction",
                           "revenue_year1_mad", "investment_items", "jobs_to_create", "start_date"],
}
MADE_BY_DOSSIER = tuple(NEEDED)

SKIP_WORDS = ("je ne sais pas", "sais pas", "idk", "i dont know", "i don't know", "inconnu", "pas encore", "default", "par defaut", "par défaut")


def needed(doc_ids, record, include_optional=False):
    """Fields still missing for these documents, in question order. Optional fields are only returned on request."""
    want = []
    for d in doc_ids:
        want += NEEDED.get(d, [])
    out = []
    for k in KEYS:
        if k in want and not has(record, k) and (include_optional or not BY_KEY[k]["optional"]):
            if k in record.get("_skipped", []):
                continue
            out.append(k)
    return out


def has(record, key):
    v = record.get(key)
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, list):
        return bool(v)
    return True


def value(record, key):
    """The record's value, or the documented default for assumed parameters."""
    return record[key] if has(record, key) else DEFAULTS.get(key)


# ----------------------------------------------------------------------------------------------------- coercion
_NUM = re.compile(r"-?\d[\d\s .,]*")


def to_number(text):
    """'1 200 000', '1,2 MDH', '350 000 DH', '350k' -> float (MAD). None if no number."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    t = re.sub("[\u00a0\u2007\u2009\u202f]", " ", str(text or "").lower())
    m = _NUM.search(t)
    if not m:
        return None
    raw = m.group(0).strip().replace(" ", " ")
    mult = 1.0
    after = t[m.end():m.end() + 12]
    if re.match(r"\s*(mdh|millions?|m\b)", after):
        mult = 1_000_000.0
    elif re.match(r"\s*(kdh|k\b|milliers?)", after):
        mult = 1_000.0
    if " " in raw.strip() and re.fullmatch(r"\d{1,3}( \d{3})+([.,]\d+)?", raw.strip()):
        raw = raw.replace(" ", "")
    else:
        raw = raw.split(" ")[0]
    if "," in raw and "." in raw:
        raw = raw.replace(",", "") if raw.rfind(".") > raw.rfind(",") else raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        head, _, tail = raw.rpartition(",")
        raw = head.replace(",", "") + "." + tail if len(tail) != 3 else raw.replace(",", "")
    elif raw.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):
        raw = raw.replace(".", "")
    try:
        return float(raw) * mult
    except ValueError:
        return None


def parse_items(text):
    """Lines or ';' separated 'label : amount' -> [{'label','amount_mad'}]; lines without an amount are ignored."""
    items = []
    for part in re.split(r"[;\n]+", str(text or "")):
        part = part.strip(" -•*\t")
        if not part:
            continue
        m = re.search(r"(.*?)[:=]\s*(.+)$", part) or re.search(r"(.*?)\s+(\d[\d\s.,]*\s*(?:mdh|kdh|k|dh|mad)?)$", part, re.I)
        if not m:
            continue
        label, amount = m.group(1).strip(" -•*"), to_number(m.group(2))
        if label and amount is not None and amount >= 0:
            items.append({"label": label[:80], "amount_mad": round(amount)})
    return items


def coerce(key, raw):
    """(value, None) or (None, reason). Never raises."""
    spec = BY_KEY.get(key)
    if spec is None:
        return None, "unknown field"
    kind = spec["kind"]
    if kind == "text":
        s = re.sub(r"\s+", " ", str(raw if raw is not None else "")).strip()
        if len(s) < 2:
            return None, "empty"
        if key in ("ice", "rc_number") and (not re.search(r"\d{3,}", s) or re.search(r"non communiqu|en cours|à compléter", s, re.I)):
            return None, "not an identifier"
        return s[:1500], None
    if kind in ("number", "pct", "int"):
        n = to_number(raw)
        if n is None or n < 0:
            return None, "not a positive number"
        if kind == "pct" and n > 100:
            return None, "a percentage cannot exceed 100"
        if kind == "int":
            return int(round(n)), None
        return (round(n, 2) if kind == "pct" else float(round(n))), None
    if kind == "items":
        items = raw if isinstance(raw, list) else parse_items(raw)
        clean = []
        for it in items:
            if isinstance(it, dict) and str(it.get("label", "")).strip():
                a = to_number(it.get("amount_mad"))
                if a is not None and a >= 0:
                    clean.append({"label": str(it["label"]).strip()[:80], "amount_mad": round(a)})
        return (clean, None) if clean else (None, "no line with an amount")
    return None, "unsupported"


def parse_answer(key, text):
    """Interview answer for one field -> (value or None, skip_flag). Used when no model is available."""
    t = (text or "").strip()
    low = t.lower()
    if any(w in low for w in SKIP_WORDS) and BY_KEY[key]["kind"] != "text":
        return None, True
    if BY_KEY[key]["kind"] == "text" and low in ("skip", "passer", "je ne sais pas"):
        return None, True
    v, _ = coerce(key, t)
    return v, False