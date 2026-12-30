"""Étape IV : programmes retenus, profil, fiche, CV, équilibre du plan, pièces justificatives, construction."""
import json
import os
from datetime import date

from agents import schema
from agents import tools as atools
from dossier import agent as dag
from dossier import cv as cvmod
from dossier import fields as dfields
from dossier import pieces as dpieces
from dossier import specimens as dspec
from dossier import templates as dtpl
from kb import documents as kbdocs
from kb import goal as kgoal
from rag.gemini import api_key

from . import ServiceError, revue, snippets
from .identity import verified
from .texts import PROGS, TAG, clean_values, form_groups, has_dossier, pname, show_value

GROUPS_FR = {"promoter": "Vous", "company": "L'entreprise", "project": "Le projet", "investment": "Investissements", "financing": "Financement",
             "forecast": "Prévisions"}


# ---------------------------------------------------------------- partagé avec la page Streamlit
def identity_of(ss):
    return {"verified": verified(ss), "data": ss.get("confirmed", {})}


def sync(ss, A, thread):
    """Donne à l'assistant l'identité vérifiée, les réponses de l'étape Piste (une fois par jeu de réponses), puis l'âge et le sexe lus sur la
    carte s'ils manquent. -> l'état de l'assistant."""
    identity = identity_of(ss)
    if not A.started(thread):
        A.start(thread, identity)
    elif identity["verified"] and not A.state(thread).get("identity", {}).get("verified"):
        A.set_identity(thread, identity)
    state = A.state(thread)
    sig = json.dumps(ss.get("goal_profile") or {}, sort_keys=True, default=str)
    if ss.get("goal_profile") and ss.get("_goal_sig") != sig:
        A.set_profile(thread, ss["goal_profile"])
        ss["_goal_sig"] = sig
        state = A.state(thread)
    known = state.get("profile", {})
    free = {k: v for k, v in atools.identity_profile(identity, date.today()).items() if k not in known} if identity["verified"] else {}
    if free:
        A.set_profile(thread, free)
        state = A.state(thread)
    return state


def programme_ids(profile):
    """Les programmes dont FundPilot sait rédiger des documents."""
    return {pid for pid in PROGS if has_dossier(pid, profile)}


def merge_selection(ss, state, ids):
    """Programmes retenus = ceux déjà choisis + une nouvelle piste + ceux confirmés dans l'aide. Un programme retiré n'est pas remis."""
    confirmed = list(state.get("packs", {}))
    route = [x for x in (ss.get("goal_route") or {}).get("ids", []) if x in ids]
    now = [x for x in ss.get("sel_programs", []) if x in ids]
    add = [c for c in confirmed if c not in ss.get("_seen_chat", [])]
    if ss.get("_route_sig") != route:
        add += route
        ss["_route_sig"] = route
    ss["sel_programs"] = [x for x in dict.fromkeys(now + add) if x in ids]
    ss["_seen_chat"] = confirmed


def known_lines(profile):
    return [f"{kgoal.fieldname(k, 'fr')} : {show_value(k, v)}" for k, v in profile.items() if k in schema.LABEL]


def writable(prog, profile):
    """Les documents du programme que FundPilot rédige."""
    return [d for d in kbdocs.resolve(prog, profile) if d["id"] in dtpl.BUILDERS]


def doc_labels(docs):
    return {d["id"]: f"{dtpl.display_name(d['id'])}  [{TAG[d['confidence']]}]" for d in docs}


def open_dossier(store, pid, chosen):
    """Le dossier en cours ; si le choix de documents change, les réponses déjà données sont gardées."""
    if pid in store and store[pid]["doc_ids"] == chosen:
        return dag.Dossier.from_dict(store[pid])
    return dag.Dossier(chosen, (store.get(pid) or {}).get("record"))


def save_fiche(dos, typed, suggestions):
    """Enregistre les réponses non vides. -> les messages d'erreur."""
    errs = []
    for k, text in typed.items():
        if text.strip():
            ok, note = dos.answer(k, text)
            if ok:
                suggestions.pop(k, None)
            else:
                errs.append(note)
    return errs


def current_cv(record):
    cur = cvmod.normalize(record.get("cv"))
    if cvmod.is_empty(cur) and dfields.has(record, "education_experience"):
        cur = cvmod.from_text(record["education_experience"])
    return cur


def save_cv(dos, profile, experiences, education, skills, languages, tools, achievements):
    new = cvmod.normalize({"profile": profile, "experiences": cvmod.parse_experiences(experiences), "education": cvmod.parse_education(education),
                           "skills": cvmod.parse_list(skills), "languages": cvmod.parse_languages(languages), "tools": cvmod.parse_list(tools),
                           "achievements": [x.strip() for x in achievements.splitlines() if x.strip()]})
    dos.record["cv"] = new
    if cvmod.to_text(new):
        dos.record["education_experience"] = cvmod.to_text(new)


def pack_files(out, needs, held):
    """Les fichiers du dossier et les pièces numérotées, comme les attend le pack d'envoi."""
    return {**out["files"], **{"pieces/" + name: data for name, data in dpieces.numbered(needs, held).values()}}


# ---------------------------------------------------------------- textes réutilisables
def reused(desk):
    """Les sortes de textes de ce dossier reprises d'un texte validé, et pas modifiées depuis."""
    return {k for k, t in desk.ss.get("reused", {}).get(desk.pid, {}).items() if snippets.tidy(snippets.value(desk.dos.record, k)) == t}


def keep_reused(desk, offered):
    """Après un enregistrement : note les textes proposés que la personne a gardés tels quels."""
    got = {k: t for k, t in offered.items() if snippets.tidy(snippets.value(desk.dos.record, k)) == t}
    desk.ss.setdefault("reused", {}).setdefault(desk.pid, {}).update(got)


# ---------------------------------------------------------------- actions de l'API
class Desk:
    """Un programme retenu, ouvert dans la session. `save()` range le dossier dans ss["dossiers"]."""

    def __init__(self, ss, state, pid):
        if pid not in ss.get("sel_programs", []):
            raise ServiceError("Ce programme n'est pas retenu.")
        self.ss, self.pid, self.prog, self.profile = ss, pid, PROGS[pid], state.get("profile", {})
        self.docs = writable(self.prog, self.profile)
        ids, pick = [d["id"] for d in self.docs], ss.get("docs_pick", {}).get(pid)
        self.chosen = ids if pick is None else [i for i in ids if i in pick]                 # par défaut, tous
        self.store = ss.setdefault("dossiers", {})
        self.dos = open_dossier(self.store, pid, self.chosen)
        self.dos.record.update(dag.derive_from_profile(self.dos.record, self.profile))
        self.sugg = ss.setdefault("dossier_sugg", {}).setdefault(pid, {})
        self.held = ss.setdefault("pieces", {}).setdefault(pid, {})
        self.needs = dpieces.needed(self.prog, self.profile)
        ss.setdefault("dossier_chosen", {})[pid] = self.chosen
        self.save()

    def save(self):
        self.store[self.pid] = self.dos.to_dict()


def set_programmes(ss, state, ids):
    if not isinstance(ids, list) or not set(ids) <= programme_ids(state.get("profile", {})):
        raise ServiceError("Programme inconnu.")
    ss["sel_programs"] = [p for p in dict.fromkeys(ids)]


def set_profile(ss, A, thread, values):
    _, bad = A.set_profile(thread, clean_values(values))
    if bad:
        raise ServiceError(" ".join(f"{kgoal.fieldname(k, 'fr')} : {why}" for k, why in bad.items()))


def set_documents(ss, state, pid, ids):
    d = Desk(ss, state, pid)
    known = [x["id"] for x in d.docs]
    if not isinstance(ids, list) or not set(ids) <= set(known):
        raise ServiceError("Document inconnu.")
    ss.setdefault("docs_pick", {})[pid] = [i for i in known if i in ids]
    Desk(ss, state, pid)


def load_plan(desk, name, data, llm):
    """Un business plan existant remplit la fiche. -> le résumé à afficher."""
    try:
        text = desk.dos.load_upload(name, data, llm)
    except dag.UploadError as e:
        raise ServiceError(str(e)) from None
    desk.save()
    if desk.dos.rejected:
        text += " Non retenu (introuvable dans le document ou invalide) : " + ", ".join(dfields.BY_KEY[k]["label"] for k in desk.dos.rejected) + "."
    return text


def fill(desk, answers):
    miss, offered = desk.dos.missing(), snippets.proposals(desk.dos.record)
    errs = save_fiche(desk.dos, {k: str(v)[:4000] for k, v in answers.items() if k in miss}, desk.sugg)
    keep_reused(desk, offered)
    desk.save()
    return errs


def suggest(desk, llm):
    keys = [k for k in desk.dos.missing() if k in dag.SUGGESTIBLE]
    desk.sugg.update(dag.suggest_texts(desk.dos.record, keys, llm))
    return "" if desk.sugg else "Aucune proposition utilisable : écrivez ces points vous-même."


CV_KEYS = ("profile", "experiences", "education", "skills", "languages", "tools", "achievements")


def set_cv(desk, form):
    offered = snippets.proposals(desk.dos.record)
    save_cv(desk.dos, *(str(form.get(k) or "")[:8000] for k in CV_KEYS))
    keep_reused(desk, offered)
    desk.ss.setdefault("cv_prop", {}).pop(desk.pid, None)
    desk.save()


def propose_cv(desk, llm):
    kept = snippets.proposals(desk.dos.record).get("cv_profile") or (snippets.value(desk.dos.record, "cv_profile") if "cv_profile" in reused(desk) else "")
    if kept:                                                # déjà validé : pas d'appel au modèle
        desk.ss.get("cv_prop", {}).pop(desk.pid, None)
        return
    desk.ss.setdefault("cv_prop", {})[desk.pid] = cvmod.propose_profile(desk.dos.record, current_cv(desk.dos.record), llm)[0]


def balance(desk, key):
    opt = next((o for o in dag.balance_options(desk.dos.record) if o["key"] == key), None)
    if opt is None:
        raise ServiceError("Cette correction n'est plus nécessaire.")
    desk.dos.record[opt["key"]] = opt["value"]
    desk.save()


def add_piece(desk, piece, name, data):
    if piece not in [n["id"] for n in desk.needs]:
        raise ServiceError("Cette pièce n'est pas demandée par ce programme.")
    ok, why, name, data = dpieces.receive(name, data)
    if not ok:
        raise ServiceError(why)
    desk.held[piece] = (name, data)


def demo():
    return os.environ.get("FUNDPILOT_DEMO") == "1"


def add_specimens(desk):
    if not demo():
        raise ServiceError("Réservé au mode démonstration.")
    desk.held.update(dspec.make([n for n in desk.needs if n["id"] not in desk.held], desk.dos.record, identity_of(desk.ss)["data"]))


def build_job(desk, gaps=False):
    """Contrôle les verrous et renvoie le travail à faire : une fonction (llm, progression) -> dossier, sans accès à la session."""
    identity = identity_of(desk.ss)
    if not identity["verified"]:
        raise ServiceError("L'identité doit être vérifiée pour créer le dossier.")
    if not desk.chosen:
        raise ServiceError("Choisissez au moins un document.")
    if desk.dos.missing() and not gaps:
        raise ServiceError("Il manque des informations : complétez la fiche, ou construisez avec des mentions « À compléter ».")
    dos, prog, profile, annex = dag.Dossier.from_dict(json.loads(json.dumps(desk.dos.to_dict()))), desk.prog, dict(desk.profile), dpieces.for_documents(desk.needs, desk.held)
    profile_text = snippets.proposals(dos.record).get("cv_profile")
    if profile_text:                                        # proposé dans le formulaire du CV, même s'il n'a pas été ouvert
        dos.record["cv"] = {**(dos.record.get("cv") or {}), "profile": profile_text}
    validated = {f for f, k in snippets.FIELDS.items() if k in reused(desk)}
    return lambda llm, progress: dag.build_all(dos, prog, identity, profile, llm, progress=progress, pieces=annex, validated=validated)


# ---------------------------------------------------------------- vue
def _cv_view(desk):
    rec = desk.dos.record
    cur = current_cv(rec)
    tips = cvmod.hints(rec.get("cv")) if rec.get("cv") else []
    prop, kept = desk.ss.get("cv_prop", {}).get(desk.pid), snippets.proposals(rec).get("cv_profile", "")
    return {"profile": prop or cur["profile"] or kept, "reused": not prop and (bool(kept) or "cv_profile" in reused(desk)), "experiences": cvmod.format_experiences(cur["experiences"]),
            "education": cvmod.format_education(cur["education"]), "skills": ", ".join(cur["skills"]), "languages": cvmod.format_languages(cur["languages"]),
            "tools": ", ".join(cur["tools"]), "achievements": "\n".join(cur["achievements"]), "tips": tips}


def _out_view(desk):
    out = desk.ss.get("dossier_out", {}).get(desk.pid)
    if not out:
        return None
    rep = out["report"]
    return {"ready": rep["ready_count"], "total": rep["total"], "findings": [{"level": lv, "text": t} for lv, t in rep["findings"]],
            "files": sorted(out["files"]), "pieces": len(dpieces.numbered(desk.needs, desk.held))}


def desk_view(desk, llm_on):
    miss, st = desk.dos.missing(), dpieces.status(desk.needs, desk.held)
    offered = snippets.proposals(desk.dos.record)
    kept = {f: offered[k] for f, k in snippets.FIELDS.items() if k in offered}
    can_suggest = llm_on and any(k in dag.SUGGESTIBLE for k in miss) and dfields.has(desk.dos.record, "project_summary")
    groups = []
    for g in dict.fromkeys(dfields.BY_KEY[k]["group"] for k in miss):
        groups.append({"label": GROUPS_FR.get(g, g), "fields": [
            {"key": k, "question": dfields.BY_KEY[k]["question"], "kind": dfields.BY_KEY[k]["kind"], "suggestion": desk.sugg.get(k) or kept.get(k, ""),
             "reused": k in kept and not desk.sugg.get(k)}
            for k in miss if dfields.BY_KEY[k]["group"] == g]})
    pieces = []
    for p in desk.needs:
        f = desk.held.get(p["id"])
        pieces.append({"id": p["id"], "label": p["label"], "help": p["help"], "required": p["required"],
                       "tag": "obligatoire" if p["required"] else ("usuelle" if p["confidence"] == "typical" else "demandée"),
                       "file": {"name": f[0], "kb": len(f[1]) // 1024 or 1} if f else None})
    b = desk.ss.get("build", {}).get(desk.pid)
    return {"id": desk.pid, "name": pname(desk.pid), "published": desk.prog["application_requirements"]["documents_status"] == "published",
            "documents": [{"id": i, "label": lab, "chosen": i in desk.chosen} for i, lab in doc_labels(desk.docs).items()],
            "missing": len(miss), "groups": groups, "can_suggest": can_suggest, "has_suggestions": bool(desk.sugg),
            "reused": [snippets.KINDS[k] for k in snippets.KINDS if k in reused(desk)],
            "cv": _cv_view(desk) if "cv_promoters" in desk.chosen else None, "balance": [{"key": o["key"], "label": o["label"]} for o in dag.balance_options(desk.dos.record)],
            "pieces": {"items": pieces, "provided": st["provided"], "total": st["total"], "ratio": st["ratio"], "missing_required": len(st["missing_required"])},
            "build": {k: b[k] for k in ("running", "fraction", "text", "error")} if b else None, "out": _out_view(desk),
            "revue": revue.resume(desk.ss, desk.pid, api_key())}


def view(ss, state, llm_on):
    profile = state.get("profile", {})
    ids = programme_ids(profile)
    sel = ss.get("sel_programs", [])
    desks = [Desk(ss, state, p) for p in sel]
    return {"verified": verified(ss), "route": (ss.get("goal_route") or {}).get("name"), "llm": llm_on, "demo": demo(),
            "available": [{"id": p, "name": pname(p)} for p in PROGS if p in ids], "selected": sel, "known": known_lines(profile),
            "profile": form_groups(profile), "desks": [desk_view(d, llm_on) for d in desks],
            "snippets": snippets.view([d.dos.record for d in desks]),
            "can_send": any(p in ss.get("dossier_out", {}) for p in sel)}


def file_bytes(ss, pid, name):
    return ((ss.get("dossier_out", {}).get(pid) or {}).get("files") or {}).get(name)
