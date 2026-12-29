"""The facts the agent may use, and the check that every typed value comes from them.

The agent never types a value out of its own head: each fill names the fact(s) it comes from, and `grounded` verifies that the
value is that fact (after the formatting changes a form needs: digits only, JJ/MM/AAAA, no spaces) or is made only of words that
are in the cited facts (a shortened or merged text). Answers the user gives during a run become facts too ("user.1", ...)."""
import re
import unicodedata

CITIES = ["Casablanca", "Rabat", "Salé", "Kénitra", "Marrakech", "Fès", "Meknès", "Tanger", "Tétouan", "Agadir", "Oujda"]
MONTHS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8, "septembre": 9,
          "octobre": 10, "novembre": 11, "decembre": 12}
# documents the dossier builder makes, and what the user has to bring
DOC_TITLES = {"cv_promoters": "CV du porteur de projet (Word, fait par FundPilot)", "business_plan": "Business plan (Word, fait par FundPilot)",
              "financing_plan": "Plan de financement (Word, fait par FundPilot)", "financial_forecasts": "Prévisions financières sur 5 ans (Word, fait par FundPilot)",
              "feasibility_study": "Étude de faisabilité (Word, fait par FundPilot)", "opportunity_note": "Note d'opportunité (Word, fait par FundPilot)",
              "market_study": "Étude de marché (Word, fait par FundPilot)", "company_presentation": "Présentation de l'entreprise (Word, fait par FundPilot)",
              "cin_copy": "Copie de la CIN (à fournir par l'utilisateur)", "bank_letter": "Lettre d'accord de principe de la banque (à fournir par l'utilisateur)",
              "rc_extract": "Extrait du registre de commerce (à fournir par l'utilisateur)", "quotes_proforma": "Devis ou factures pro forma (à fournir par l'utilisateur)",
              "lease_or_title": "Bail ou titre de propriété (à fournir par l'utilisateur)",
              "project_sheet": "Fiche projet (Word, fait par FundPilot)", "sworn_declaration": "Déclaration sur l'honneur (Word, fait par FundPilot)",
              "programme_budget": "Budget du programme (Word, fait par FundPilot)", "project_presentation_traction": "Présentation du projet et traction (Word, fait par FundPilot)",
              "esg_note": "Note ESG (Word, fait par FundPilot)", "credit_request_form": "Demande de crédit (Word, fait par FundPilot)",
              "investment_declaration_form": "Déclaration d'investissement (Word, fait par FundPilot)", "tech_start_annex_1": "Annexe 1 Tech Start (Word, fait par FundPilot)",
              "tech_start_annex_2": "Annexe 2 Tech Start (Word, fait par FundPilot)",
              "statuts": "Statuts de la société (à fournir par l'utilisateur)", "tax_compliance_certificate": "Attestation de régularité fiscale (à fournir par l'utilisateur)",
              "cnss_certificate": "Attestation CNSS (à fournir par l'utilisateur)", "financial_statements": "États financiers (à fournir par l'utilisateur)",
              "bank_statements": "Relevés bancaires (à fournir par l'utilisateur)"}
# documents only the user can bring: listed as 'not available' until a file is given
USER_DOCS = ("cin_copy", "bank_letter", "rc_extract", "quotes_proforma", "lease_or_title", "statuts", "tax_compliance_certificate", "cnss_certificate",
             "financial_statements", "bank_statements")


# what says who the person is, or what they wrote. Left out: codes and choices from fixed lists (status, city, bank), which are also words of the form's labels
PRIVES = ("identite.nom", "identite.prenom", "identite.cin", "identite.date_naissance", "identite.adresse", "contact.", "entreprise.nom", "entreprise.ice", "entreprise.rc",
          "projet.intitule", "projet.description", "projet.probleme_besoin", "projet.offre", "portail.mre_carte", "portail.numero_ae", "user.")


def plain(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9/ ]+", " ", s)).strip()


def digits(s):
    return re.sub(r"\D", "", str(s))


def to_number(s):
    t = re.sub(r"[\s\u00a0\u202f]", "", str(s)).replace(",", ".")
    t = re.sub(r"(?i)(mad|dh|dhs)$", "", t)
    try:
        return float(t)
    except ValueError:
        return None


def amount(v):
    """An amount in MAD as a whole number, the only form a portal takes: 250000.0, "250 000", "250.000", "250000 MAD" -> 250000. What is not an amount is returned as it is."""
    s = re.sub(r"(?i)\s*(mad|dhs?)\.?\s*$", "", str(v).strip())
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):              # 250.000 or 1,200,000: thousands (a dirham has no third decimal)
        return int(digits(s))
    n = None if v is None or isinstance(v, bool) else to_number(s)
    return v if n is None else int(round(n))


def date_forms(raw):
    """-> ('day', 'JJ/MM/AAAA') or ('month', (mm, yyyy)) or None."""
    s = str(raw).strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return "day", f"{m[3]}/{m[2]}/{m[1]}"
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return "day", s
    m = re.fullmatch(r"(?i)\s*(?:(?:debut|début|en|vers|d'ici)\s+)?([a-zéûô]+)\s+(\d{4})\s*", s)
    if m and plain(m[1]) in MONTHS:
        return "month", (MONTHS[plain(m[1])], int(m[2]))
    m = re.fullmatch(r"(\d{1,2})/(\d{4})", s)
    if m:
        return "month", (int(m[1]), int(m[2]))
    return None


def words(s):
    return [w for w in plain(s).split() if w]


class Facts:
    """key -> (description in French, raw value). Raw values are not altered (except amounts, see amount()): the agent converts them to the form's format."""

    def __init__(self):
        self.items = {}
        self.files = {}          # doc id -> (file name, bytes, available)
        self.consent = False     # the user agreed that the agent ticks the declarations
        self._n = 0

    def add(self, key, desc, value):
        if value is None or str(value).strip() == "":
            return
        self.items[key] = (desc, value)

    def get(self, key):
        it = self.items.get(key)
        return None if it is None else it[1]

    def add_answer(self, text, desc="réponse de l'utilisateur"):
        self._n += 1
        key = f"user.{self._n}"
        self.items[key] = (desc, text)
        return key

    def sensibles(self):
        """The values that must never reach the audit log (audit/masque.py takes them out of any text). Read at each write: an answer given during the run counts."""
        out = []
        for k, (_, v) in list(self.items.items()):
            if k.startswith(PRIVES):
                d = date_forms(v)
                out += [str(v), *([d[1]] if d and d[0] == "day" else [])]
        return out

    def listing(self):
        """What the agent sees when it asks for the list of facts (values are not shown: it must look each one up)."""
        return [{"key": k, "description": d} for k, (d, _) in self.items.items()]

    def doc_listing(self):
        return [{"document": k, "title": DOC_TITLES.get(k, k), "available": bool(v[2]), "file_name": v[0] if v[2] else None}
                for k, v in self.files.items()]

    def grounded(self, value, sources):
        """-> (ok, reason). `sources`: one key or a list of keys."""
        srcs = [sources] if isinstance(sources, str) else list(sources or [])
        if not srcs:
            return False, "Give the fact key(s) this value comes from (source)."
        raws = []
        for k in srcs:
            if k not in self.items:
                return False, f"Unknown fact '{k}'. Use list_facts to see the keys, or ask_user."
            raws.append(str(self.items[k][1]))
        val = str(value).strip()
        for raw in raws:
            if plain(val) == plain(raw) or (digits(val) and digits(val) == digits(raw) and len(digits(val)) >= 5 and re.fullmatch(r"[\d\s+().-]+", raw.strip() or "x")):
                return True, ""
            a, b = to_number(val), to_number(raw)
            if a is not None and b is not None and abs(a - b) < 1e-9 and re.fullmatch(r"[\d\s.,]+", val.strip()):
                return True, ""
            df = date_forms(raw)
            if df and re.fullmatch(r"\d{2}/\d{2}/\d{4}", val):
                if df[0] == "day" and df[1] == val:
                    return True, ""
                if df[0] == "month" and (int(val[3:5]), int(val[6:])) == df[1]:
                    return True, ""
        # a shortened or merged text: its words must come from the cited facts
        vw = words(val)
        pool = set(w for r in raws for w in words(r))
        if len(vw) >= 4 and pool:
            outside = [w for w in vw if w not in pool]
            if len(outside) / len(vw) <= 0.10:
                return True, ""
            return False, f"{len(outside)} word(s) are not in the cited facts (for example '{outside[0]}'): do not add information."
        return False, "The value does not match the cited fact(s). Copy the fact exactly or change only its format (digits only, JJ/MM/AAAA...)."


def build_facts(identity, profile, record, files=None, dossier_docs=None):
    """identity: {'verified', 'data': {...}}, profile: the matching profile, record: the dossier answers.
    files: {doc id: (file name, bytes)} that FundPilot built. Returns Facts."""
    F = Facts()
    d = (identity or {}).get("data", {})
    F.add("identite.nom", "Nom de famille du porteur (carte d'identité)", d.get("last_name"))
    F.add("identite.prenom", "Prénom du porteur", d.get("first_name"))
    F.add("identite.cin", "Numéro de CIN", d.get("cin_number"))
    F.add("identite.date_naissance", "Date de naissance (AAAA-MM-JJ)", d.get("birth_date"))
    F.add("identite.sexe", "Sexe (M ou F)", d.get("sex"))
    F.add("identite.adresse", "Adresse personnelle", d.get("address"))
    addr = plain(d.get("address", ""))
    for c in CITIES:
        if plain(c) in addr:
            F.add("identite.ville", "Ville de résidence (déduite de l'adresse)", c)
            break
    F.add("contact.telephone", "Téléphone du porteur", record.get("phone"))
    F.add("contact.email", "Adresse e-mail du porteur", record.get("email"))
    F.add("entreprise.statut_juridique", "Forme juridique d'après le profil (code)", profile.get("legal_status"))
    if profile.get("company_age_years") is not None:
        F.add("entreprise.age_annees", "Âge de l'entreprise en années (0 = pas encore créée)", profile.get("company_age_years"))
    F.add("entreprise.nom", "Nom (ou nom prévu) de l'entreprise", record.get("company_name"))
    F.add("entreprise.secteur", "Secteur d'activité d'après le profil (code)", profile.get("sector"))
    F.add("entreprise.effectif", "Nombre de salariés actuel", record.get("employees_current"))
    if profile.get("annual_turnover_mdh") is not None:
        F.add("entreprise.ca_mad", "Chiffre d'affaires du dernier exercice en MAD", int(round(float(profile["annual_turnover_mdh"]) * 1_000_000)))
    F.add("entreprise.ice", "ICE de l'entreprise", record.get("ice"))
    F.add("entreprise.rc", "Numéro de registre de commerce", record.get("rc"))
    F.add("projet.intitule", "Intitulé du projet", record.get("project_title"))
    F.add("projet.description", "Résumé du projet", record.get("project_summary"))
    F.add("projet.probleme_besoin", "Problème et besoin auquel répond le projet", record.get("need_problem"))
    F.add("projet.offre", "Offre de produits et services", record.get("offer"))
    F.add("projet.emplois_a_creer", "Nombre d'emplois à créer", record.get("jobs_to_create"))
    F.add("projet.date_demarrage", "Date ou mois de démarrage prévu", record.get("start_date"))
    F.add("projet.ville", "Ville du projet", record.get("city"))
    items = record.get("investment_items") or []
    whole = lambda v: n if isinstance(n := amount(v), int) else 0
    inv = sum(whole(i.get("amount_mad")) for i in items) + whole(record.get("working_capital_mad"))
    ask = amount(record.get("amount_requested_mad"))
    if ask is None and profile.get("amount_needed_mdh") is not None:
        ask = int(round(float(profile["amount_needed_mdh"]) * 1_000_000))
    own = amount(record.get("own_contribution_mad"))
    if own is None and inv and isinstance(ask, int):
        own = inv - ask - whole(record.get("other_funding_mad"))
    if inv:
        F.add("financement.investissement_total_mad", "Coût total de l'investissement en MAD (équipements + fonds de roulement)", inv)
    F.add("financement.montant_demande_mad", "Montant du financement demandé en MAD", ask)
    F.add("financement.apport_personnel_mad", "Apport personnel en MAD", own)
    F.add("financement.duree_mois", "Durée du financement en mois", record.get("loan_duration_months"))
    for doc_id, (name, data) in (files or {}).items():
        F.files[doc_id] = (name, data, True)
    for doc_id in USER_DOCS:
        F.files.setdefault(doc_id, (None, None, False))
    return F