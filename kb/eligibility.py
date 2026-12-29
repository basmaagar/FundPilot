"""Deterministic eligibility checker. No LLM: rules in programs.json are evaluated against a profile.
Verdicts: eligible / ineligible / unknown (a hard rule cannot be evaluated: field missing).
Rule nodes: a leaf {field, op, value}, or {any_of: [nodes]}, or {all_of: [nodes]} (nestable)."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
OPS = {"<", "<=", ">", ">=", "between", "in", "not_in", "is_true", "is_false", "intersects"}

# --- Réponses du profil -> notions des règles ---------------------------------------------------------------------------------
# Quelle réponse à « Secteur » vaut « industrie » (règles qui disent « opérant dans l'industrie », comme Istitmar) :
#   - oui : « Industrie » seulement ;
#   - à confirmer : les secteurs qui mêlent fabrication et autre chose (l'agroalimentaire transforme ou cultive, le textile fabrique
#     ou vend, l'artisanat et l'énergie aussi) et « Autre ». Aucune source lue ne tranche : c'est à l'organisme de le faire ;
#   - non : tous les autres secteurs de la liste.
INDUSTRY_YES = ("industry",)
INDUSTRY_TO_CONFIRM = ("agri_food", "textile_leather", "crafts", "energy_green", "other")
# Un programme « réservé aux entreprises » : une société, existante ou en création, remplit la condition. Une personne physique, un
# auto-entrepreneur, une coopérative ou une association ne sont jamais déclarés éligibles d'office : à confirmer par l'organisme.
COMPANY_FORMS = ("sarl", "sa", "none_yet")
# Le chiffre d'affaires par tranche, quand le montant exact n'est pas donné (MDH hors taxes ; le montant exact l'emporte toujours).
# Une règle n'est tranchée que si toute la tranche la remplit, ou aucune partie ; les bornes seules ne comptent pas.
TURNOVER_BANDS = {"lt_1": (0, 1), "1_10": (1, 10), "10_200": (10, 200), "200_500": (200, 500), "gt_500": (500, float("inf"))}

def load_kb(path=None):
    with open(path or os.path.join(HERE, "programs.json"), encoding="utf-8") as f:
        return json.load(f)

def load_territories():
    with open(os.path.join(HERE, "territories.json"), encoding="utf-8") as f:
        return json.load(f)

def derive(p):
    p = dict(p)
    if p.get("planned_stable_jobs") is not None and p.get("project_cost_mdh"):
        p["jobs_per_mdh"] = p["planned_stable_jobs"] / p["project_cost_mdh"]
    if "woman_manager" not in p and p.get("sex") in ("F", "M"):
        p["woman_manager"] = p["sex"] == "F"
    if p.get("legal_status") == "none_yet" and p.get("company_age_years") is None:
        p["company_age_years"] = 0
    if p.get("province"):
        t = load_territories()
        p["province_category"] = "A" if p["province"] in t["A"] else "B" if p["province"] in t["B"] else "none"
    if p.get("sector") and p["sector"] not in INDUSTRY_TO_CONFIRM:
        p["is_industry"] = p["sector"] in INDUSTRY_YES
    if p.get("legal_status") in COMPANY_FORMS:
        p["is_company"] = True
    return p

def check_band(band, op, val):
    """Three-valued comparison of a whole turnover bracket with a threshold: None when the bracket straddles it."""
    lo, hi = TURNOVER_BANDS[band]
    if op in ("<", "<="): return True if hi <= val else False if lo >= val else None
    if op in (">", ">="): return True if lo >= val else False if hi <= val else None
    if op == "between": return True if val[0] <= lo and hi <= val[1] else False if hi <= val[0] or lo >= val[1] else None
    return None

def check(c, p):
    """True / False / None (unknown) for a leaf."""
    v = p.get(c["field"])
    if v is None:
        if c["field"] == "annual_turnover_mdh" and p.get("turnover_band") in TURNOVER_BANDS:
            return check_band(p["turnover_band"], c["op"], c.get("value"))
        return None
    op, val = c["op"], c.get("value")
    if op == "<": return v < val
    if op == "<=": return v <= val
    if op == ">": return v > val
    if op == ">=": return v >= val
    if op == "between": return val[0] <= v <= val[1]
    if op == "in": return v in val
    if op == "not_in": return v not in val
    if op == "is_true": return bool(v) is True
    if op == "is_false": return bool(v) is False
    if op == "intersects": return bool(set(v if isinstance(v, list) else [v]) & set(val))
    raise ValueError("unknown operator " + op)

def node(n, p):
    """Three-valued evaluation of a rule node."""
    if "any_of" in n:
        res = [node(x, p) for x in n["any_of"]]
        if any(x is True for x in res): return True
        return None if any(x is None for x in res) else False
    if "all_of" in n:
        res = [node(x, p) for x in n["all_of"]]
        if any(x is False for x in res): return False
        return None if any(x is None for x in res) else True
    return check(n, p)

check_rule = node  # kept for older callers

def leaves(n):
    if "any_of" in n: return [l for x in n["any_of"] for l in leaves(x)]
    if "all_of" in n: return [l for x in n["all_of"] for l in leaves(x)]
    return [n]

DERIVED_FROM = {"jobs_per_mdh": ["planned_stable_jobs", "project_cost_mdh"], "woman_manager": ["sex"], "province_category": ["province"],
                "is_industry": ["sector"], "is_company": ["legal_status"]}

def missing_fields(r, p):
    """Profile fields that would have to be given to evaluate this rule (derived fields expanded)."""
    out = []
    for c in leaves(r):
        if p.get(c["field"]) is None:
            out += [x for x in DERIVED_FROM.get(c["field"], [c["field"]]) if p.get(x) is None]
    return list(dict.fromkeys(out))

def evaluate(program, profile):
    p = derive(profile)
    unmet, unknown, soft_notes, met = [], [], [], []
    for r in program["eligibility_rules"]:
        res = node(r, p)
        item = {"id": r["id"], "text": r["text"], "source": r["source"]}
        if r.get("needs_check"): item["needs_check"] = r["needs_check"]
        if res is None: item["needs"] = missing_fields(r, p)
        if res is True: met.append(item)
        elif res is None and r.get("if_missing") == "note" and item["needs"]:      # not answered yet: said, without changing the verdict
            soft_notes.append({**item, "result": "to_confirm"})
        elif r["hard"]:
            (unmet if res is False else unknown).append(item)
        else:
            soft_notes.append({**item, "result": "not_met" if res is False else "unknown"})
    mods = [m["text"] for m in program["benefit_modifiers"] if node(m["if"], p) is True]
    verdict = "ineligible" if unmet else ("unknown" if unknown else "eligible")
    return {"program_id": program["id"], "name": program["name"], "verdict": verdict, "met": met,
            "unmet": unmet, "unknown": unknown, "soft_notes": soft_notes, "benefits": mods,
            "verification": program.get("verification", {}).get("status", "unverified")}

def evaluate_all(profile, kb=None):
    kb = kb or load_kb()
    order = {"eligible": 0, "unknown": 1, "ineligible": 2}
    return sorted((evaluate(pr, profile) for pr in kb["programs"]), key=lambda r: order[r["verdict"]])

if __name__ == "__main__":
    prof = json.load(open(sys.argv[1], encoding="utf-8")) if len(sys.argv) > 1 else {}
    for r in evaluate_all(prof):
        print(f'{r["verdict"]:10} {r["program_id"]:22} [{r["verification"]}] unmet={[x["id"] for x in r["unmet"]]} unknown={[x["id"] for x in r["unknown"]]}')