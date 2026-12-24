"""Deterministic financial forecast. The language model never computes a figure: it only writes around these numbers.

Inputs come from the project record (fields.py); parameters the user did not give are the documented defaults of
fields.DEFAULTS and are reported back as assumptions, so the documents can say 'hypothèse à confirmer'.
Simplifications (stated in the documents): no VAT, no working-capital variation beyond the initial need, tax is 0 in loss years
and losses are not carried forward (conservative), investments are depreciated straight-line."""
from . import fields as F

YEARS = 5


def annuity(principal, annual_rate_pct, months):
    """Monthly payment of a level-payment loan."""
    if months <= 0 or principal <= 0:
        return 0.0
    r = annual_rate_pct / 100.0 / 12.0
    return principal / months if r == 0 else principal * r / (1 - (1 + r) ** -months)


def loan_schedule(principal, annual_rate_pct, months, years=YEARS):
    """Yearly interest and principal repaid + the monthly payment and the balance at the end of each year."""
    pay, r, bal = annuity(principal, annual_rate_pct, months), annual_rate_pct / 100.0 / 12.0, float(principal)
    rows = []
    for y in range(1, years + 1):
        interest = principal_paid = 0.0
        for m in range((y - 1) * 12 + 1, y * 12 + 1):
            if m > months or bal <= 0:
                break
            i = bal * r
            p = min(pay - i, bal)
            interest, principal_paid, bal = interest + i, principal_paid + p, bal - p
        rows.append({"year": y, "interest": interest, "principal": principal_paid, "balance": max(bal, 0.0)})
    return pay, rows


def monthly_year1(rec, c):
    """Year-1 monthly cash plan. Simplification (stated in the document): revenue and costs are spread evenly over 12 months,
    the loan is drawn at month 0, tax is not paid in year 1. Returns a list of 12 dicts."""
    g = lambda k: float(F.value(rec, k) or 0)
    rev, cogs_pct, sal, fixed = g("revenue_year1_mad") / 12, g("cogs_pct"), g("salaries_monthly_mad"), g("other_fixed_costs_year_mad") / 12
    pay, bal, r = c["monthly_payment"], float(c["loan"]), c["rate_pct"] / 100 / 12
    cash, out = max(c["sources_total"] - c["uses_total"], 0.0), []
    for m in range(1, 13):
        i = bal * r if m <= c["months"] and bal > 0 else 0.0
        p = min(pay - i, bal) if m <= c["months"] and bal > 0 else 0.0
        bal -= p
        cost = rev * cogs_pct / 100 + sal + fixed
        net = rev - cost - i - p
        cash += net
        out.append({"month": m, "revenue": rev, "costs": cost, "debt_service": i + p, "net": net, "cash_end": cash})
    return out


def compute(rec):
    """Full forecast for the record. Missing numbers count as 0 and are listed in `missing`."""
    g = lambda k: F.value(rec, k)
    num = lambda k: float(g(k) or 0)
    items = rec.get("investment_items") or []
    invest = float(sum(i["amount_mad"] for i in items))
    wc, loan, own, other = num("working_capital_mad"), num("amount_requested_mad"), num("own_contribution_mad"), num("other_funding_mad")
    months, rate = int(g("loan_duration_months") or 0), float(g("interest_rate_pct"))
    uses, sources = invest + wc, loan + own + other
    pay, sched = loan_schedule(loan, rate, months)
    rev1, growth = num("revenue_year1_mad"), float(g("revenue_growth_pct"))
    cogs_pct, sal_m, fixed1 = float(g("cogs_pct") or 0), num("salaries_monthly_mad"), num("other_fixed_costs_year_mad")
    tax_rate, sal_g, fix_g = float(g("tax_rate_pct")), float(g("salary_growth_pct")), float(g("fixed_costs_growth_pct"))
    dep_years = int(g("depreciation_years"))
    rows, cash, cum_cf = [], max(sources - uses, 0.0), 0.0
    payback = None
    for y in range(1, YEARS + 1):
        s = sched[y - 1]
        revenue = rev1 * (1 + growth / 100) ** (y - 1)
        cogs = revenue * cogs_pct / 100
        gross = revenue - cogs
        salaries = sal_m * 12 * (1 + sal_g / 100) ** (y - 1)
        fixed = fixed1 * (1 + fix_g / 100) ** (y - 1)
        ebitda = gross - salaries - fixed
        dep = invest / dep_years if y <= dep_years else 0.0
        ebt = ebitda - dep - s["interest"]
        tax = max(ebt, 0.0) * tax_rate / 100
        net = ebt - tax
        service = s["interest"] + s["principal"]
        cash_flow = net + dep - s["principal"]
        cash += cash_flow
        cum_cf += net + dep
        if payback is None and uses > 0 and cum_cf >= uses:
            payback = y
        rows.append({"year": y, "revenue": revenue, "cogs": cogs, "gross_margin": gross, "salaries": salaries, "fixed_costs": fixed,
                     "ebitda": ebitda, "depreciation": dep, "interest": s["interest"], "ebt": ebt, "tax": tax, "net_income": net,
                     "principal": s["principal"], "debt_service": service, "cash_flow": cash_flow, "cash_end": cash,
                     "loan_balance": s["balance"], "dscr": ((ebitda - tax) / service) if service > 0 else None,
                     "net_margin_pct": (net / revenue * 100) if revenue else None})
    y1 = rows[0]
    gm_ratio = (1 - cogs_pct / 100)
    breakeven = ((y1["salaries"] + y1["fixed_costs"] + y1["depreciation"] + y1["interest"]) / gm_ratio) if gm_ratio > 0 else None
    out = {"investment_total": invest, "working_capital": wc, "uses_total": uses, "loan": loan, "own": own, "other": other,
           "sources_total": sources, "gap": uses - sources, "own_share_pct": (own / uses * 100) if uses else None,
           "loan_share_pct": (loan / uses * 100) if uses else None, "months": months, "rate_pct": rate, "monthly_payment": pay,
           "rows": rows, "breakeven_revenue_year1": breakeven, "payback_year": payback,
           "assumptions": {k: g(k) for k in sorted(F.ASSUMED) if k in ("tax_rate_pct", "salary_growth_pct", "fixed_costs_growth_pct", "depreciation_years")}
                          | {k: g(k) for k in ("interest_rate_pct", "revenue_growth_pct")},
           "assumed_defaults": [k for k in F.ASSUMED if not F.has(rec, k)],
           "missing": [k for k in F.FINANCE if not F.has(rec, k)]}
    out["monthly"] = monthly_year1(rec, out)
    out["flags"] = flags(out)
    return out


def flags(c):
    """Findings a banker would raise, as (code, level, French text). Deterministic; shown in the documents and the report."""
    f = []
    if c["missing"]:
        f.append(("missing_inputs", "error", "Données chiffrées manquantes : " + ", ".join(F.BY_KEY[k]["label"] for k in c["missing"]) + "."))
    if abs(c["gap"]) > 1:
        f.append(("financing_gap", "error", f"Le plan de financement n'est pas équilibré : besoins {fmt(c['uses_total'])} MAD, ressources {fmt(c['sources_total'])} MAD "
                                            f"(écart {fmt(c['gap'])} MAD)."))
    if c["own_share_pct"] is not None and c["uses_total"] and c["own_share_pct"] < 10:
        f.append(("low_own_contribution", "warning", f"L'apport personnel ne représente que {c['own_share_pct']:.0f} % des besoins : les banques demandent souvent 10 à 30 %."))
    rows = c["rows"]
    if rows[0]["ebitda"] < 0:
        f.append(("negative_ebitda", "warning", "L'excédent brut d'exploitation de l'année 1 est négatif."))
    if any(r["net_income"] < 0 for r in rows[:3]):
        f.append(("early_losses", "warning", "Le résultat net est négatif au cours des trois premières années."))
    low = [r["year"] for r in rows if r["dscr"] is not None and r["dscr"] < 1.2]
    if low:
        f.append(("weak_debt_cover", "warning", "La capacité de remboursement est faible (ratio de couverture de la dette inférieur à 1,2, repère courant des banques et non un seuil fixé par Tamwilcom) en année(s) " + ", ".join(map(str, low)) + "."))
    if any(r["cash_end"] < 0 for r in rows):
        f.append(("negative_cash", "error", "La trésorerie devient négative : le plan n'est pas finançable en l'état."))
    if c["assumed_defaults"]:
        f.append(("assumed", "info", "Hypothèses par défaut utilisées (à confirmer) : " + ", ".join(F.ASSUMED_LABEL[k] for k in sorted(c["assumed_defaults"])) + "."))
    return f


def fmt(x, decimals=0):
    """French number format: 1 234 567 (narrow no-break space), comma decimals."""
    if x is None:
        return "-"
    s = f"{abs(x):,.{decimals}f}".replace(",", " ").replace(".", ",")
    return ("-" if x < 0 and round(abs(x), decimals) != 0 else "") + s


def numbers_in(c, rec):
    """Every figure a drafted text may legitimately quote (used by the checker to catch invented numbers)."""
    nums = set()
    def add(v):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            for d in (0, 1, 2):
                nums.add(round(abs(v), d))
            nums.add(round(abs(v) / 1_000_000, 1))
            nums.add(round(abs(v) / 1_000_000, 2))
            nums.add(round(abs(v) / 1000))
    for k, v in c.items():
        if isinstance(v, (int, float)):
            add(v)
    for r in c["rows"]:
        for v in r.values():
            add(v)
    for k in F.KEYS:
        v = rec.get(k)
        if isinstance(v, (int, float)):
            add(v)
        elif isinstance(v, list):
            for it in v:
                add(it.get("amount_mad"))
    for v in c["assumptions"].values():
        add(v)
    return nums