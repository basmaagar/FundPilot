"""Chemin A, « je connais mon programme » : les questions de ses règles, puis le verdict du moteur de règles."""
from kb import documents as kbdocs
from kb import eligibility as elig

from . import ServiceError
from .texts import P, PROGS, VERDICT, clean_values, form_groups, has_dossier, pname, program_card


def pick_default(ss):
    """Le programme affiché : celui déjà choisi, sinon celui de la piste retenue, sinon le premier."""
    if ss.get("prog_pick") not in PROGS:
        first = ((ss.get("goal_route") or {}).get("ids") or [None])[0]
        ss["prog_pick"] = first if first in PROGS else next(iter(PROGS))
    return ss["prog_pick"]


def needed_fields(ss, pid):
    """Les champs que les règles exigent. Un champ déjà posé reste affiché : une valeur donnée ne fait pas disparaître sa question."""
    answers = ss.setdefault("prog_answers", {})
    known = ss.setdefault("prog_asked", {}).setdefault(pid, [])
    for profile in ({}, answers):
        for it in elig.evaluate(PROGS[pid], profile)["unknown"]:
            known.extend(n for n in dict.fromkeys(it.get("needs", [])) if n not in known)
        for it in elig.evaluate(PROGS[pid], profile)["soft_notes"]:                # une condition obligatoire restée sans réponse
            if it["result"] == "to_confirm":
                known.extend(n for n in it["needs"] if n not in known)
    if "annual_turnover_mdh" in known and "turnover_band" not in known:            # une seule question, deux façons d'y répondre
        known.insert(known.index("annual_turnover_mdh") + 1, "turnover_band")
    return list(known)


def questions(answers, needs):
    """Les questions à compter : le montant exact et la tranche de chiffre d'affaires n'en font qu'une."""
    if "turnover_band" not in needs:
        return needs
    return [n for n in needs if n != ("annual_turnover_mdh" if answers.get("turnover_band") and answers.get("annual_turnover_mdh") is None else "turnover_band")]


def count_done(answers, needs):
    return sum(1 for n in needs if answers.get(n) not in (None, "", []))


def choose(ss, pid):
    if pid not in PROGS:
        raise ServiceError("Programme inconnu.")
    ss["prog_pick"] = pid


def answer(ss, values):
    ss.setdefault("prog_answers", {}).update(clean_values(values, only=needed_fields(ss, pick_default(ss))))


def keep(ss, pid):
    """Continuer : le programme devient la piste retenue et ses réponses le profil."""
    ss["goal_route"] = {"name": pname(pid), "ids": [pid]}
    ss["goal_profile"] = dict(ss.get("prog_answers") or {})


def proceed(ss):
    pid = pick_default(ss)
    if elig.evaluate(PROGS[pid], ss.get("prog_answers") or {})["verdict"] == "ineligible":
        raise ServiceError("Selon les règles publiées, vous ne remplissez pas les conditions de ce programme.")
    if not has_dossier(pid):
        raise ServiceError("FundPilot ne rédige pas encore les documents de ce programme.")
    keep(ss, pid)


def view(ss):
    pid = pick_default(ss)
    prog, needs = PROGS[pid], needed_fields(ss, pid)
    answers = ss["prog_answers"]
    docs = kbdocs.resolve(prog, {})
    res = elig.evaluate(prog, answers)
    return {"programmes": [{"id": p, "name": pname(p)} for p in PROGS], "pick": pid,
            "intro": {"name": pname(pid), "summary": P(prog["summary"]), "terms": [P(t) for t in prog["terms"][:4]],
                      "documents": [d.get("label_fr") or d.get("label", d["id"]) for d in docs[:8]], "more_documents": len(docs) > 8},
            "groups": form_groups(answers, set(needs)), "done": count_done(answers, questions(answers, needs)),
            "total": len(questions(answers, needs)),
            "verdict": res["verdict"], "verdict_label": VERDICT[res["verdict"]][0], "card": program_card(res, answers), "has_dossier": has_dossier(pid)}
