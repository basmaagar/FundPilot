"""The profile schema shared by the funding page and the agents: field list, validation, answer parsing.

Every value that reaches a profile (typed in a form, extracted by an LLM, parsed from a reply) goes through
coerce(): unknown fields are dropped, types and ranges checked, enums matched. An LLM can therefore never
write something the eligibility engine does not understand.
"""
import re
import unicodedata

from agents import fr_labels as FR
from kb import eligibility as elig

SECTORS = ["real_estate", "fishing_deep_sea", "agri_food", "textile_leather", "tourism", "ict_digital", "energy_green",
           "health", "education", "crafts", "industry", "transport_logistics", "other"]
TERR = elig.load_territories()
PROVINCES = sorted(TERR["A"] + TERR["B"]) + ["Other (not a listed province)"]
SPEC = [  # (key, label, kind, options, group)
    ("age", "Age", "int", None, "About you"),
    ("sex", "Sex", "enum", ["F", "M"], "About you"),
    ("employment_status", "Current situation", "enum", ["employed", "student", "unemployed", "self_employed"], "About you"),
    ("residence_abroad", "Living abroad (Moroccan resident abroad)", "bool", None, "About you"),
    ("returned_resident", "Moroccan who returned permanently to Morocco", "bool", None, "About you"),
    ("has_received_public_support", "Already received public support", "bool", None, "About you"),
    ("priority_groups", "Priority groups", "multi", ["rural", "young_woman", "no_diploma", "disability", "neet"], "About you"),
    ("legal_status", "Legal status", "enum", ["none_yet", "auto_entrepreneur", "personne_physique", "sarl", "sa", "cooperative", "association", "other"], "Your business"),
    ("company_age_years", "Company age (years, 0 if not created)", "float", None, "Your business"),
    ("company_creation_year", "Creation year", "int", None, "Your business"),
    ("sector", "Sector", "enum", SECTORS, "Your business"),
    ("province", "Province or prefecture of the project", "enum", PROVINCES, "Your business"),
    ("annual_turnover_mdh", "Annual turnover (MDH)", "float", None, "Your business"),
    ("turnover_band", "Annual turnover bracket (if the exact figure is not known)", "enum", list(elig.TURNOVER_BANDS), "Your business"),
    ("employees", "Employees today", "int", None, "Your business"),
    ("cnss_registered", "Registered with the CNSS", "bool", None, "Your business"),
    ("women_majority_capital", "Women hold the majority of the capital", "bool", None, "Your business"),
    ("woman_manager", "A woman runs the company", "bool", None, "Your business"),
    ("large_company_capital_pct", "Capital held by a company with turnover above 200 MDH (%)", "float", None, "Your business"),
    ("has_public_shareholder", "A public body or public enterprise is a shareholder", "bool", None, "Your business"),
    ("debt_ratio", "Debt ratio (debt / equity) before the new credit", "float", None, "Your business"),
    ("is_innovative_startup", "Innovative startup", "bool", None, "Your project"),
    ("stage", "Project stage", "enum", ["idea", "poc_validated", "prototype_mvp", "launched", "growing"], "Your project"),
    ("has_patent", "Holds a patent", "bool", None, "Your project"),
    ("purpose", "What the money is for", "enum", ["working_capital", "equipment", "expansion", "creation", "consulting_support"], "Your project"),
    ("project_cost_mdh", "Total project cost (MDH)", "float", None, "Your project"),
    ("amount_needed_mdh", "Amount you need to borrow or receive (MDH)", "float", None, "Your project"),
    ("own_contribution_pct", "Your own contribution (% of cost)", "float", None, "Your project"),
    ("planned_stable_jobs", "Stable jobs you plan to create", "int", None, "Your project"),
]
BY_KEY = {k: dict(label=l, kind=kind, options=o, group=g) for k, l, kind, o, g in SPEC}
LABEL = {k: v["label"] for k, v in BY_KEY.items()}
LABEL.update({"jobs_per_mdh": "Planned jobs and project cost", "province_category": "Province or prefecture"})
PERCENT = {"own_contribution_pct", "large_company_capital_pct"}
INT_RANGE = {"age": (15, 100), "company_creation_year": (1900, 2100), "employees": (0, 100000), "planned_stable_jobs": (0, 100000)}
# What to ask first, before anything the programs' unknown rules ask for
BASICS = ["legal_status", "company_age_years", "sector", "annual_turnover_mdh", "amount_needed_mdh",
          "purpose", "age", "sex", "province"]

MAD = 1_000_000                                        # 1 MDH = 1 000 000 MAD : la seule conversion du projet pour les saisies


def is_money(key):
    return key.endswith("_mdh")


def to_mdh(mad):
    return mad / MAD


def to_mad(mdh):
    """Des dirhams entiers : 0,1 + 0,2 MDH ne devient pas 300000.00000000006 MAD."""
    return round(mdh * MAD)


def show_mad(mdh, lang="fr"):
    return f"{to_mad(mdh):,} MAD".replace(",", " " if lang == "fr" else ",")


def _amount(text, lang):
    """Un montant écrit dans le chat -> MDH, ou None s'il n'est pas sûr. « 1,5 MDH », « 2 millions », « 500 000 DH », « 1500000 ».
    Un petit nombre sans unité (« 3 ») peut vouloir dire 3 MAD ou 3 MDH : il est redemandé, jamais deviné.
    (La question anglaise, sans écran dans l'interface React, demande des MDH : là, un petit nombre est en MDH.)"""
    n, t = _number(text), re.sub(r"[^a-z]+", " ", unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower())
    if n is None or n < 0:
        return None
    if re.search(r"\b(mdh|mmad|millions?|m dh|m mad)\b", t):
        return n
    if re.search(r"\b(mille|k|kdh|kmad)\b", t):
        return n / 1000
    return to_mdh(n) if n == 0 or n >= 1000 or re.search(r"\b(dhs?|mad|dirhams?)\b", t) else n if lang == "en" else None


YES = {"yes", "y", "true", "oui", "o", "1", "ok", "yep", "yeah", "si", "bien sur"}
NO = {"no", "n", "false", "non", "0", "nope", "nan"}
SKIP = {"skip", "pass", "unknown", "i dont know", "dont know", "idk", "not sure", "no idea", "je ne sais pas",
        "jsp", "pas sur", "ne sais pas", "sais pas", "?", "passer", "je passe", "pas sure", "aucune idee"}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9% ]+", " ", s.replace("_", " ")).strip()


def is_skip(text):
    t = norm(text)
    return t in SKIP or t.startswith(("skip", "i dont know", "je ne sais pas", "not sure", "passer", "je passe"))


def _number(raw):
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(raw).replace(" ", "").replace(" ", ""))
    return float(m.group(0).replace(",", ".")) if m else None


def coerce(key, raw):
    """(value, None) if `raw` is a valid value for the field, else (None, reason)."""
    spec = BY_KEY.get(key)
    if spec is None:
        return None, "unknown field"
    kind, opts = spec["kind"], spec["options"]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, "empty"
    if kind in ("int", "float"):
        n = _number(raw)
        if n is None:
            return None, "not a number"
        lo, hi = INT_RANGE.get(key, (0, 100 if key in PERCENT else 1e9))
        if not lo <= n <= hi:
            return None, f"out of range ({lo} to {hi})"
        return (int(round(n)) if kind == "int" else n), None
    if kind == "bool":
        if isinstance(raw, bool):
            return raw, None
        t = norm(raw)
        if t in YES:
            return True, None
        if t in NO:
            return False, None
        return None, "not yes or no"
    if kind == "enum":
        t = norm(raw)
        for o in opts:
            if t == norm(o) or t == norm(o.split(" (")[0]) or t == norm(FR.option(key, o)):
                return ("other" if o.startswith("Other") else o), None
        hits = [o for o in opts if len(t) >= 3 and (t in norm(o) or norm(o) in t or t in norm(FR.option(key, o)) or norm(FR.option(key, o)) in t)]
        if len(hits) == 1:
            return ("other" if hits[0].startswith("Other") else hits[0]), None
        return None, "not one of the options"
    if kind == "multi":
        items = raw if isinstance(raw, (list, tuple)) else re.split(r"[,;/]| and | et ", str(raw))
        out = []
        for it in items:
            v, err = coerce_one_option(it, opts, key)
            if v and v not in out:
                out.append(v)
        return (out or None), (None if out else "no valid option")
    return None, "unsupported"


def coerce_one_option(raw, opts, key=None):
    t = norm(raw)
    for o in opts:
        if t == norm(o) or (key and t == norm(FR.option(key, o))):
            return o, None
    return None, "no match"


def coerce_many(updates):
    """({valid key: value}, {key: reason}) for a dict of proposed updates."""
    ok, bad = {}, {}
    for k, v in (updates or {}).items():
        val, err = coerce(k, v)
        if err:
            bad[k] = err
        else:
            ok[k] = val
    return ok, bad


def label(key, lang="en"):
    """The name of a field, in English (the engine's) or in French (what the person reads)."""
    if lang == "fr":
        return FR.FORM.get(key) or LABEL.get(key, key)
    return LABEL.get(key, key)


def question(key, lang="en"):
    spec = BY_KEY[key]
    if lang == "fr":
        q = FR.QUESTION.get(key) or FR.FORM.get(key, spec["label"]) + " ?"
        if spec["kind"] == "bool":
            q += " (oui / non)"
        elif spec["options"] and not q.endswith("(plusieurs possibles)"):
            q += " (" + ", ".join(FR.option(key, o.split(" (")[0]) if o != "Other (not a listed province)" else FR.option(key, o)
                                  for o in spec["options"][:12]) + (", ..." if len(spec["options"]) > 12 else "") + ")"
        return q
    q = spec["label"] + "?" if not spec["label"].endswith("?") else spec["label"]
    if spec["kind"] == "bool":
        q += " (yes / no)"
    elif spec["options"]:
        q += " (" + ", ".join(o.split(" (")[0] for o in spec["options"]) + ")"
    return q


def parse_answer(key, text, lang="en"):
    """Deterministic parse of a free-text reply for ONE asked field -> ({key: value}, skipped: bool)."""
    if is_skip(text):
        return {}, True
    if is_money(key):
        text = _amount(text, lang)
    v, err = coerce(key, text)
    return ({key: v} if not err else {}), False