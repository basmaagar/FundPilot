"""Transparent ranking of the programs a user is eligible (or may be eligible) for. No LLM.

score = sum(weight * component), every component between 0 and 1, and the parts are returned so the
advisor can explain the order and a user can check it. Ineligible programs and programs whose deadline has
passed are left out (with the reason)."""
from datetime import date

from kb import eligibility as elig

WEIGHTS = {"eligibility": 0.40, "coverage": 0.20, "verification": 0.20, "benefits": 0.10, "deadline": 0.10}
VERIFICATION = {"verified_official": 1.0, "partly_verified": 0.7, "unconfirmed_on_operator_page": 0.4}
URGENT_DAYS = 180


def _rule(text, fr):
    if not fr:
        return text
    from kb import goal
    return goal.kbtext("rules", text, "fr")


def _field(n):
    from kb import goal
    return goal.fieldname(n, "fr")


def _benefit(b):
    from kb import goal
    return goal.kbtext("benefits", b, "fr")


def _days_left(deadline, today):
    d = (deadline or {}).get("date")
    if not d or deadline.get("type") in ("rolling", "unknown"):
        return None
    try:
        return (date.fromisoformat(d) - today).days
    except ValueError:
        return None


def components(program, result, profile, today, lang="en"):
    fr = lang == "fr"
    need = profile.get("amount_needed_mdh")
    cap = program.get("funding_max_mdh")
    if need and cap:
        coverage = min(1.0, cap / need)
        if fr:
            cov_why = (f"couvre jusqu'à {cap:g} MDH des {need:g} MDH nécessaires" if cap < need
                       else f"son plafond de {cap:g} MDH couvre les {need:g} MDH nécessaires")
        else:
            cov_why = (f"covers up to {cap:g} MDH of the {need:g} MDH needed" if cap < need
                       else f"its ceiling of {cap:g} MDH covers the {need:g} MDH needed")
    else:
        coverage, cov_why = 0.5, ("montant nécessaire ou plafond du programme inconnu" if fr else "amount needed or program ceiling not known")
    unknown = len(result["unknown"])
    elig_score = 1.0 if result["verdict"] == "eligible" else max(0.3, 0.6 - 0.05 * unknown)
    days = _days_left(program.get("deadline"), today)
    deadline = 0.7 if days is None else (1.0 if days <= URGENT_DAYS else 0.8)
    benefits = min(1.0, 0.5 + 0.25 * len(result["benefits"]))
    return {"eligibility": elig_score, "coverage": coverage, "verification": VERIFICATION.get(result["verification"], 0.3),
            "benefits": benefits, "deadline": deadline}, cov_why, days


def rank(results, profile, kb=None, today=None, lang="en"):
    fr = lang == "fr"
    kb = kb or elig.load_kb()
    today = today or date.today()
    progs = {p["id"]: p for p in kb["programs"]}
    ranked, excluded = [], []
    for r in results:
        p = progs[r["program_id"]]
        if r["verdict"] == "ineligible":
            excluded.append({"program_id": p["id"], "name": (p.get("name_fr") or p["name"]) if fr else p["name"],
                             "reason": "; ".join(_rule(x["text"], fr) for x in r["unmet"])})
            continue
        parts, cov_why, days = components(p, r, profile, today, lang)
        if days is not None and days < 0:
            excluded.append({"program_id": p["id"], "name": (p.get("name_fr") or p["name"]) if fr else p["name"],
                             "reason": (f"échéance dépassée ({p['deadline']['date']})" if fr else f"deadline passed ({p['deadline']['date']})")})
            continue
        why = [cov_why]
        if r["verdict"] == "eligible":
            why.insert(0, "toutes les règles obligatoires sont remplies" if fr else "all the hard rules are met")
        else:
            needs = sorted({n for x in r["unknown"] for n in x.get("needs", [])})
            why.insert(0, ("à confirmer : " + ", ".join(_field(n) for n in needs)) if fr else "still to confirm: " + ", ".join(needs))
        if r["benefits"]:
            why.append(("vous concerne : " + " | ".join(_benefit(b) for b in r["benefits"])) if fr else "applies to you: " + " | ".join(r["benefits"]))
        if days is not None:
            why.append(f"échéance {p['deadline']['date']} ({days} jours restants)" if fr else f"deadline {p['deadline']['date']} ({days} days left)")
        ranked.append({"program_id": p["id"], "name": (p.get("name_fr") or p["name"]) if fr else p["name"], "verdict": r["verdict"], "verification": r["verification"],
                       "score": round(sum(WEIGHTS[k] * v for k, v in parts.items()), 3), "parts": parts, "why": why,
                       "instrument": p["instrument"], "benefits": r["benefits"],
                       "unknown_fields": sorted({n for x in r["unknown"] for n in x.get("needs", [])})})
    ranked.sort(key=lambda x: (-x["score"], x["name"]))
    for i, x in enumerate(ranked, 1):
        x["rank"] = i
    return {"ranked": ranked, "excluded": excluded}