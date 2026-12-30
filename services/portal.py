"""Étape V : préparer, lancer et suivre l'agent de dépôt (submitter/job.py, dans son propre processus), puis le récépissé et sa confirmation.

L'agent ne pose aucune question en route : tout est demandé avant le départ. Ce qui manque arrête l'exécution avant l'envoi et se complète ici."""
import hashlib
import os
import re

from delivery import receipt as dreceipt
from dossier import pieces as dpieces
from dossier import templates as dtpl
from submitter import facts as SF
from submitter import history as shistory
from submitter import job as sjob
from submitter import needs as SN
from submitter import policy as SPOL
from submitter.run import PROGRAM_TEXT

from . import ServiceError
from .dossier import identity_of
from .texts import PROGS, pname

STATUS_FR = {"needs_info": "il manque des informations", "error": "erreur", "cannot_continue": "impossible de continuer", "refused": "refusé",
             "declined": "refusé par vous", "stopped": "arrêté"}
NATURES = {"champ": "Champ", "choix": "Choix", "case": "Case", "piece": "Pièce"}
GARDE = " Vos réponses et vos pièces sont gardées tant que la page reste ouverte : fermez cette exécution pour relancer l'agent."
ARRET_FR = {"aucun": "Agent arrêté à votre demande. Rien n'a été soumis au portail." + GARDE,
            "incertain": "Agent arrêté à votre demande, mais vous aviez déjà approuvé l'envoi : il est peut-être parti. Vérifiez sur le portail avant de relancer.",
            "recu": "Agent arrêté à votre demande, mais le portail avait déjà enregistré la demande. Retrouvez son récépissé sur le portail ; ne relancez pas.",
            "inconnu": "Agent arrêté à votre demande. Le journal d'audit est illisible : vérifiez sur le portail si une demande est partie avant de relancer."}
MAIL_FR = {"queued": "envoi en cours par n8n...", "sent": "envoyé", "failed": "ÉCHEC", "unknown": "pas de réponse de n8n (vérifiez ses exécutions)"}


def default_url():
    return os.environ.get("FUNDPILOT_PORTAL_URL", "https://basmaagar.github.io/guichet-demo/")


# ---------------------------------------------------------------- partagé avec la page Streamlit
def check_answers(values):
    """Les réponses du formulaire d'avant départ. -> les messages d'erreur."""
    return [f"{(SN.CATALOGUE.get(k) or {}).get('label', k)} : {SN.validate(k, v)}" for k, v in values.items() if SN.validate(k, v)]


def launch(ss, pid, out, chosen, record, identity, profile, to=None, url=None):
    """Démarre l'agent avec les documents, les pièces déposées et les réponses données avant le départ."""
    ctx = ss.setdefault("sub_ctx", {}).setdefault(pid, {})
    if url:
        ctx["url"] = url
    if to is not None:
        ctx["to"] = to
    files = {did: (dtpl.FILENAMES[did] + ".docx", out["files"][dtpl.FILENAMES[did] + ".docx"]) for did in chosen
             if dtpl.FILENAMES[did] + ".docx" in out["files"]}
    files.update(dpieces.numbered(dpieces.needed(PROGS[pid], profile), ss.get("pieces", {}).get(pid, {})))      # les pièces absentes restent « non disponibles »
    ss.setdefault("sub_ok", set()).discard(pid)
    d = sjob.start(ctx.get("url") or default_url(), pid, "auto", identity, profile, record or {}, files,
                   answers=ss.get("portal_ans", {}).get(pid, {}), consent=ss.get("portal_consent", {}).get(pid, False))
    ss.setdefault("sub_job", {})[pid] = d
    if ss.get("sid"):
        _STARTED.setdefault(ss["sid"], []).append(d)
    ss.setdefault("sub_notify", {})[pid] = {"to": (ctx.get("to") or "").strip() or None,
                                            "docs": [(n, hashlib.sha256(b).hexdigest()) for _, (n, b) in sorted(files.items())]}


def confirm_receipt(ss, pid, res, dl, identity):
    """Une fois par récépissé : l'historique local et, si une adresse a été donnée, l'e-mail de confirmation (n8n).
    -> {'to', 'request' (ou None), 'error'}"""
    ref, info = res["reference"], ss.setdefault("sub_notify", {}).get(pid, {})
    docs, name, err = info.get("docs", []), PROGS[pid]["name"], ""
    if not shistory.has(ref):
        shistory.add(ref, pid, name, res.get("verified"), docs)
    to, rid = info.get("to"), ss.setdefault("sub_mail", {}).get(ref)
    if to and not rid and res.get("verified"):
        try:
            rec = dreceipt.send_receipt(dl, to, name, ref, res.get("verified"), docs, cin=identity.get("data", {}).get("cin_number"), program_id=pid)
            rid = ss["sub_mail"][ref] = rec["request_id"]
            shistory.add(ref, pid, name, res.get("verified"), docs, email_request=rid, email_domain=to.split("@")[1].lower())
        except dreceipt.DeliveryError as e:
            err = str(e)
    return {"to": to, "request": rid, "error": err}


# ---------------------------------------------------------------- actions de l'API
class Counter:
    """Le guichet d'un programme dont le dossier est construit."""

    def __init__(self, ss, state, pid):
        self.out = ss.get("dossier_out", {}).get(pid)
        if pid not in ss.get("sel_programs", []) or not self.out:
            raise ServiceError("Aucun dossier n'est construit pour ce programme. Revenez à l'étape Dossier.")
        self.ss, self.pid, self.profile, self.identity = ss, pid, state.get("profile", {}), identity_of(ss)
        self.record = (ss.get("dossiers", {}).get(pid) or {}).get("record") or {}
        self.chosen = ss.get("dossier_chosen", {}).get(pid, [])
        self.held = ss.setdefault("pieces", {}).setdefault(pid, {})
        self.needs = dpieces.needed(PROGS[pid], self.profile)
        self.job = ss.get("sub_job", {}).get(pid)

    def questions(self, answers=None):
        known = {**self.ss.get("portal_ans", {}).get(self.pid, {}), **(answers or {})}
        return SN.missing(self.pid, SF.build_facts(self.identity, self.profile, self.record), self.profile, known)

    def _go(self, **kw):
        launch(self.ss, self.pid, self.out, self.chosen, self.record, self.identity, self.profile, **kw)


def start(c, url, to, answers, consent):
    """Le formulaire d'avant départ : tout est vérifié, puis l'agent part. -> False si le statut choisi appelle d'autres questions : l'agent
    n'est pas parti, le formulaire les montre."""
    if c.pid not in PROGRAM_TEXT:
        raise ServiceError("Le portail de démonstration n'a pas de formulaire pour ce programme.")
    if not c.identity["verified"]:
        raise ServiceError("Vérifiez d'abord votre identité : l'agent n'utilise que des données d'identité vérifiées.")
    if c.job:
        raise ServiceError("Une exécution est déjà en cours pour ce programme.")
    url = (url or "").strip() or default_url()
    if not re.match(r"https?://[^\s/]+", url):
        raise ServiceError("Adresse du portail non valide.")
    shown = {q["key"] for q in c.questions()}
    asked = [q["key"] for q in c.questions(answers)]          # selon le statut choisi à l'instant
    got = {k: str(answers.get(k) or "").strip()[:500] for k in asked if k in shown}
    bad = check_answers(got)
    if bad:
        raise ServiceError(" ".join(bad))
    c.ss.setdefault("portal_ans", {}).setdefault(c.pid, {}).update(got)
    c.ss.setdefault("portal_consent", {})[c.pid] = consent is True
    if set(asked) - shown:
        c.ss.setdefault("sub_ctx", {}).setdefault(c.pid, {}).update(to=(to or "").strip()[:200], url=url)
        return False
    c._go(to=(to or "").strip()[:200], url=url)
    return True


def approve(c, yes, empreinte=None):
    """La seule réponse que l'agent attend : votre accord avant l'envoi final. `empreinte` : celle de la liste affichée ; un accord ne vaut que pour elle."""
    pend = (sjob.state(c.job).get("pending") or {}) if c.job else {}
    if pend.get("type") != "approve":
        raise ServiceError("L'agent n'attend pas d'approbation.")
    if yes is True and pend.get("transmis") and pend["transmis"]["empreinte"] != empreinte:
        raise ServiceError("La liste de ce qui sera transmis a changé. Relisez-la avant d'approuver.")
    sjob.answer(c.job, yes is True)
    if yes is True:
        c.ss.setdefault("sub_ok", set()).add(c.pid)


def arreter(ss, pid):
    """« Arrêter » : immédiat, à tout moment. L'agent et son navigateur sont fermés, l'arrêt est journalisé, l'état est gardé."""
    d = (ss.get("sub_job") or {}).get(pid)
    if not d or sjob.arreter(d) is None:
        raise ServiceError("Aucun agent n'est en cours pour ce programme.")


def actifs(ss):
    """Les agents en cours de la session : le bouton « Arrêter » reste affiché tant qu'il y en a un."""
    out = []
    for pid, d in list((ss.get("sub_job") or {}).items()):
        st = sjob.state(d, etapes=False)
        if not st.get("result") and st.get("alive", True):
            out.append({"id": pid, "name": pname(pid), "relecture": (st.get("pending") or {}).get("type") == "approve"})
    return out


def _result(c):
    return (sjob.state(c.job).get("result") or {}) if c.job else {}


def piece_for(label):
    return next((d for rx, d in SPOL.DOC_RULES if re.search(rx, SF.plain(label))), None)


def complete(c, values, files, consent):
    """Ce qui manquait à l'exécution arrêtée : on le range, puis l'agent repart. values : {libellé: texte}, files : {libellé: (nom, octets)}."""
    miss = {m["label"]: m for m in _result(c).get("missing") or []}
    if not miss:
        raise ServiceError("Il n'y a rien à compléter.")
    ans, bad, known = c.ss.setdefault("portal_ans", {}).setdefault(c.pid, {}), [], {n["id"] for n in c.needs}
    for lab, m in miss.items():
        if m["kind"] == "confirm":
            continue
        if m["kind"] == "file":
            if lab not in files:
                continue
            (name, data), piece = files[lab], piece_for(lab)
            ok, why, name, data = dpieces.receive(name, data)
            if not ok:
                bad.append(f"{lab} : {why}")
            elif piece in known:
                c.held[piece] = (name, data)
            else:
                bad.append(f"{lab} : cette pièce n'est pas dans la liste de FundPilot ; joignez-la depuis la page Pièces justificatives.")
            continue
        v, k = str(values.get(lab) or "").strip()[:2000], SN.key_for_label(lab, c.pid)
        err = SN.validate(k, v) or ("Réponse vide." if k.startswith("extra:") and not v else "")
        if err:
            bad.append(f"{lab} : {err}")
        else:
            ans[k] = v
    if consent is True:
        c.ss.setdefault("portal_consent", {})[c.pid] = True
    if bad:
        raise ServiceError(" ".join(bad))
    sjob.clean(c.job)
    c._go()


def close(c):
    if c.job:
        sjob.clean(c.job)
        c.ss["sub_job"].pop(c.pid, None)


_STARTED = {}                                              # identifiant de session -> agents lancés


def forget_orphans(ss):
    """Streamlit oublie ses agents quand la page est rechargée. Ceux qui attendent quelqu'un ou qui ont fini sont arrêtés, avec leurs documents ;
    un agent en plein travail l'est au passage suivant (il peut être en train d'envoyer ce que vous venez d'approuver)."""
    mine = {str(d) for d in (ss.get("sub_job") or {}).values()}
    jobs = _STARTED.get(ss.get("sid")) or []
    for d in [d for d in jobs if str(d) not in mine]:
        st = sjob.state(d)
        if st.get("pending") or st.get("result") or not st.get("alive", True):
            sjob.clean(d)
            jobs.remove(d)


def forget_private(ss):
    """La page a été rechargée : pièces, réponses au portail et accord ne survivent pas. Un agent qui n'a pas encore votre approbation est arrêté
    (rien n'a été envoyé) ; après l'approbation, on le laisse finir pour ne pas perdre le récépissé."""
    for pid, d in list((ss.get("sub_job") or {}).items()):
        st = sjob.state(d)
        if (st.get("result") or {}).get("status") != "submitted" and not (pid in ss.get("sub_ok", ()) and st.get("alive", True) and not st.get("result")):
            sjob.clean(d)
            ss["sub_job"].pop(pid)
    for k in ("pieces", "portal_ans", "portal_consent", "sub_ctx"):
        ss.pop(k, None)


def clean_jobs(ss):
    """Arrête les agents de la session et oublie ce qu'ils avaient reçu."""
    for d in list((ss.get("sub_job") or {}).values()):
        sjob.clean(d)
    ss.pop("sub_job", None)
    _STARTED.pop(ss.get("sid"), None)


# ---------------------------------------------------------------- vue
def _step(e):
    src = e.get("source")
    return {"i": e.get("i"), "tool": e.get("tool"), "ok": bool(e.get("ok")), "label": str(e.get("label") or ""), "file": str(e.get("file") or ""),
            "source": ", ".join(src) if isinstance(src, list) else str(src or ""), "error": str(e.get("error") or "")}


def _mail_view(c, res, dl):
    m = confirm_receipt(c.ss, c.pid, res, dl, c.identity)
    if m["error"]:
        return {"level": "warning", "text": f"L'e-mail de confirmation n'a pas été envoyé : {m['error']}"}
    if m["request"]:
        st = dl.status(m["request"]) or {}
        text = f"E-mail de confirmation à {m['to'] or 'vous'} : {MAIL_FR.get(st.get('status'), st.get('status'))}"
        return {"level": "error" if st.get("status") in ("failed", "unknown") else "info", "text": text + (f" ({st['detail']})" if st.get("detail") else "")}
    if m["to"] and not res.get("verified"):
        return {"level": "warning", "text": "Pas d'e-mail de confirmation : le récépissé ne correspond pas à vos données, vérifiez-le d'abord sur le portail."}
    return None


def _run_view(c, dl):
    st = sjob.state(c.job)
    res, pend, ev = st.get("result"), st.get("pending"), st.get("events", [])
    over = bool(res) or not st.get("alive", True)
    out = {"running": not over, "policy": st.get("policy"), "fallback": bool(st.get("fallback_reason")), "count": len(ev), "steps": [_step(e) for e in ev[-60:]],
           "pending": None, "result": None}
    if not over and pend and pend["type"] in ("human", "approve"):
        out["pending"] = {"type": pend["type"], "text": pend["question"] if pend["type"] == "human" else pend["summary"][:4000],
                          "transmis": pend.get("transmis"), "mail": (c.ss.get("sub_notify", {}).get(c.pid) or {}).get("to")}
    if over and not res:
        out["result"] = {"status": "crashed", "text": "L'agent s'est arrêté de façon inattendue.", "log": sjob.worker_log(c.job) or "(pas de journal)"}
    elif over and res["status"] == "submitted":
        out["result"] = {"status": "submitted", "reference": res["reference"], "verified": bool(res.get("verified")),
                         "problems": [str(p) for p in res.get("problems", [])], "mail": _mail_view(c, res, dl)}
    elif over and res["status"] == "arrete":
        out["result"] = {"status": "stopped", "sent": res["envoi"] != "aucun", "steps_done": res["etapes"],
                         "text": ARRET_FR[res["envoi"]] + ("" if res["trace"] else " Attention : cet arrêt n'a pas pu être inscrit au journal d'audit.")}
    elif over and res["status"] == "needs_info" and res.get("missing"):
        out["result"] = {"status": "needs_info", "missing": [{"label": m["label"], "kind": m["kind"], "options": list(m.get("options") or []),
                                                              "hint": m.get("hint") or ""} for m in res["missing"]]}
    elif over:
        out["result"] = {"status": "failed", "text": f"Non soumis : {STATUS_FR.get(res['status'], res['status'])}. {res.get('summary') or ''}",
                         "log": (sjob.worker_log(c.job) or "(pas de journal)") if res["status"] == "error" else ""}
    return out


def _history(pid, dl):
    out = []
    for r in [r for r in shistory.all_records() if r.get("program_id") == pid][:10]:
        out.append({"at": r["at"], "reference": r["reference"], "verified": bool(r.get("verified")), "documents": len(r.get("documents", [])),
                    "mail": str((dl.status(r["email_request"]) or {}).get("status", "?")) if r.get("email_request") else ""})
    return out


def counter_view(c, dl, llm_on):
    st, rep, ctx = dpieces.status(c.needs, c.held), c.out["report"], c.ss.get("sub_ctx", {}).get(c.pid, {})
    mail_ok = bool(dl.enabled and dl.webhook_url)
    ans = c.ss.get("portal_ans", {}).get(c.pid, {})
    form = None
    if not c.job:
        form = {"url": ctx.get("url") or default_url(), "mail_ok": mail_ok, "to": (ctx.get("to") or c.record.get("email", "")) if mail_ok else "",
                "questions": [{**{k: q[k] for k in ("key", "question", "kind", "options", "hint", "blank")}, "value": ans.get(q["key"], "")} for q in c.questions()],
                "consent": c.ss.get("portal_consent", {}).get(c.pid, False)}
    return {"id": c.pid, "name": pname(c.pid), "has_form": c.pid in PROGRAM_TEXT, "verified": c.identity["verified"], "llm": llm_on,
            "pieces": {"provided": st["provided"], "total": st["total"], "missing_required": st["missing_required"]},
            "incomplete": rep["ready_count"] < rep["total"], "form": form, "run": _run_view(c, dl) if c.job else None, "history": _history(c.pid, dl)}


def view(ss, state, dl, llm_on, deliveries):
    pids = [p for p in ss.get("sel_programs", []) if p in ss.get("dossier_out", {})]
    return {"counters": [counter_view(Counter(ss, state, p), dl, llm_on) for p in pids],
            "deliveries": [{"status": d["status"], "programmes": d["program_ids"], "domain": d["recipient_domain"], "detail": d.get("detail") or ""}
                           for d in deliveries]}
