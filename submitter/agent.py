"""The loop: the policy (a model, or the rule-based baseline) proposes one tool call at a time; the toolbox runs it with its
guardrails; the result goes back to the policy. It ends at the receipt, on `finish`, at the step limit, or after too many failures in a row."""
import re

from .facts import digits, plain
from .plafonds import PlafondAtteint, Plafonds, message
from .tools import Toolbox


def verify_receipt(facts, receipt):
    """Compare what the portal says it received with the facts. -> list of problems (empty = consistent)."""
    if not receipt:
        return ["no receipt found"]
    flat = " ".join(f"{k} {v}" for k, v in receipt["pairs"].items())
    probs = []
    if not re.fullmatch(r"DEMO-\d{4}-[0-9A-F]{8}", receipt["reference"] or ""):
        probs.append("the reference number looks wrong")
    checks = {"CIN": facts.get("identite.cin"), "nom": facts.get("identite.nom"), "prénom": facts.get("identite.prenom"),
              "montant demandé": facts.get("financement.montant_demande_mad")}
    for what, v in checks.items():
        if v is None:
            continue
        if what == "montant demandé":
            if not any(re.search(r"financement|sollicit|investissement", plain(k)) for k in receipt["pairs"]):
                continue                       # a programme with no financing plan (hiring incentive): nothing to compare
            if digits(v) not in digits(flat):
                probs.append("the receipt does not show the requested amount")
        elif plain(v) not in plain(flat):
            probs.append(f"the receipt does not show the {what}")
    return probs


REFUS_MODELE = 3          # after this many proposals refused in a row, the model is set aside and the rules go on


def run_agent(policy, portal, facts, *, ask=None, human=None, max_steps=None, max_errors=8, on_event=None, program=None, plafonds=None):
    """`plafonds`: the spending limits (plafonds.py, environment by default); `max_steps` can only lower the number of steps."""
    tb = Toolbox(portal, facts, ask=ask, human=human, program=program, plafonds=plafonds or Plafonds.depuis_env(max_steps))
    portal.connus |= {str(facts.get(k)).lower() for k in ("portail.identifiant", "contact.email") if facts.get(k)}
    if hasattr(policy, "bind"):
        policy.bind(tb)
    status, plafond, approuver = "stopped", None, portal.approve

    def approuver_hors_temps(resume):
        with tb.compteur.pause():
            return approuver(resume)
    portal.approve = approuver_hors_temps
    try:
        status = _loop(policy, portal, tb, facts, on_event, max_errors)
    except PlafondAtteint as e:
        plafond, status = e, "step_limit" if e.nom == "etapes" else "plafond_atteint"
    except Exception as e:
        if "closed" not in str(e).lower():
            raise
        status = "browser_closed"          # the person closed the window
    finally:
        portal.approve = approuver
    try:
        receipt = portal.read_receipt()
    except Exception:
        receipt = None
    if receipt:
        status = "submitted"
    elif status == "not_approved" or plafond:
        pass
    elif tb.finished and tb.finished["outcome"] == "cannot_continue":
        status = "cannot_continue"
    elif tb.finished and tb.finished["outcome"] == "needs_info" or (tb.missing and status != "not_approved"):
        status = "needs_info"
    problems = verify_receipt(facts, receipt) if receipt else []
    return {"status": status, "reference": (receipt or {}).get("reference"), "steps": len(tb.events), "asked": tb.asked,
            "errors": sum(1 for e in tb.events if not e["ok"]), "problems": problems, "verified": bool(receipt) and not problems,
            "blocked_requests": list(portal.blocked), "missing": list(tb.missing), "events": tb.events, "trace": tb.trace, "injections": tb.injections, "etat": tb.compteur.etat(),
            "plafond": plafond.nom if plafond and not receipt else None,
            "summary": message(plafond, tb.envoi_demande) if plafond and not receipt else (tb.finished or {}).get("summary")}


def _loop(policy, portal, tb, facts, on_event, max_errors):
    status, errors, refus = "stopped", 0, 0
    basculer = getattr(policy, "basculer", lambda raison: False)
    obs = tb.call("read_page", {})
    while True:
        tb.compteur.etape()
        if tb.injections:                                # the page, a file name or the model carries an order: the rules alone go on
            basculer("injection suspectée")
        action = policy.next(obs)
        if not action:
            break
        name, args = action["tool"], action.get("args", {})
        try:
            obs = tb.call(name, args, getattr(policy, "acteur", "code"))
        except PlafondAtteint as e:
            if not (e.modele and basculer(str(e))):     # the model insists on one control: the rules take over
                raise
            obs, refus, errors = {"ok": True}, 0, 0
            continue
        refus = refus + 1 if obs.get("refus") else 0
        if refus >= REFUS_MODELE and basculer("propositions refusées"):
            refus = errors = 0
        if on_event and tb.events:
            on_event(tb.events[-1])
        errors = errors + 1 if not obs.get("ok") else 0
        if not obs.get("ok") and "not approved" in str(obs.get("error", "")):
            status = "not_approved"
            break
        if tb.finished:
            break
        if portal.read_receipt():
            status = "submitted"
            break
        if errors >= max_errors:
            status = "too_many_errors"
            break
    return status