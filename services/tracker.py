"""Suivi des demandes, après le récépissé : une fiche par programme, SANS donnée d'identité, gardée dans data/suivi.json (FUNDPILOT_TRACKER).

Le statut avance tout seul avec ce qui se passe dans l'application (dossier construit, envoi, récépissé) et ne recule jamais ; la réponse de
l'organisme est saisie à la main. Aucun modèle : prochaine action et message de relance sont des textes fixes."""
import logging
import re
from datetime import date, timedelta

from submitter import job as sjob

from . import ServiceError
from .local import JsonFile, has_id_number, known_identity, personal_data
from .texts import PROGS, pname

log = logging.getLogger("fundpilot")
FILE = JsonFile("FUNDPILOT_TRACKER", "data/suivi.json")
STATUSES = ["draft", "dossier_ready", "sent", "receipt_received", "waiting", "answered"]
LABELS = {"draft": "Brouillon", "dossier_ready": "Dossier prêt", "sent": "Envoyé", "receipt_received": "Récépissé reçu", "waiting": "En attente de réponse",
          "answered": "Réponse reçue"}
OUTCOMES = {"accepted": "Acceptée", "refused": "Refusée", "more_documents": "Documents demandés"}
NEXT = {"draft": "Complétez la fiche et construisez le dossier.",
        "dossier_ready": "Relisez les documents, puis envoyez le dossier à l'organisme.",
        "sent": "Demandez le récépissé de dépôt et notez son numéro.",
        "receipt_received": "Conservez le récépissé : il sera demandé pour toute relance.",
        "waiting": "Attendez la réponse et gardez les originaux de vos pièces à portée de main.",
        "accepted": "Prenez rendez-vous avec l'organisme pour signer la convention.",
        "refused": "Demandez le motif du refus, puis comparez les autres programmes.",
        "more_documents": "Réunissez les documents demandés, puis renvoyez le dossier.",
        "overdue": "Le délai annoncé est dépassé : relancez l'organisme."}
DATES = ("created", "updated", "sent_date", "expected_response_date")
KEYS = {"programme_id", "status", "receipt_number", "outcome", "note", *DATES}
NOTE_MAX = 280
RECEIPT = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]{2,39}")
CIN_ALONE = re.compile(r"[A-Za-z]{1,2}[-._/]?\d{5,7}")


# ---------------------------------------------------------------- écriture : tout passe par _check
def _iso(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def _check(rec, known=None):
    """La fiche n'a que les champs prévus, et aucun ne porte une donnée d'identité. Sinon ServiceError : rien n'est écrit."""
    if set(rec) != KEYS or rec["programme_id"] not in PROGS or rec["status"] not in STATUSES:
        raise ServiceError("Fiche de suivi non valide.")
    if any(rec[k] is not None and not _iso(rec[k]) for k in DATES) or not rec["created"] or not rec["updated"]:
        raise ServiceError("Date non valide.")
    if (rec["outcome"] is not None) != (rec["status"] == "answered") or rec["outcome"] not in (None, *OUTCOMES):
        raise ServiceError("Réponse non valide.")
    number, note = rec["receipt_number"], rec["note"]
    if number is not None:
        if not isinstance(number, str) or not RECEIPT.fullmatch(number):
            raise ServiceError("Numéro de récépissé non valide : 3 à 40 lettres, chiffres ou tirets, sans espace.")
        own = {re.sub(r"\W", "", v).lower() for vals in (known or {}).values() for v in vals}
        if CIN_ALONE.fullmatch(number) or re.sub(r"\W", "", number).lower() in own or personal_data(number, known):
            raise ServiceError("Ceci ressemble à une donnée personnelle, pas à un numéro de récépissé. Rien n'a été enregistré.")
    if not isinstance(note, str) or len(note) > NOTE_MAX:
        raise ServiceError(f"La note est limitée à {NOTE_MAX} caractères.")
    found = (["un numéro d'identité"] if has_id_number(note, known) else []) + personal_data(note, known)
    if found:
        raise ServiceError(f"La note contient {', '.join(found)} : le suivi ne garde aucune donnée personnelle. Rien n'a été enregistré.")


def _load():
    """Les fiches valides du fichier (une fiche modifiée à la main et non conforme est ignorée)."""
    out = {}
    for pid, rec in FILE.read().items():
        try:
            _check(rec)
            out[pid] = rec
        except (ServiceError, TypeError):
            continue
    return out


def _update(pid, change, known=None, today=None, create=False):
    """Applique change(fiche) -> False s'il n'y a rien à écrire."""
    day = (today or date.today()).isoformat()
    if pid not in PROGS:
        raise ServiceError("Programme inconnu.")
    with FILE.lock:
        all_ = _load()
        rec = all_.get(pid)
        if rec is None:
            if not create:
                raise ServiceError("Cette demande n'est pas dans le suivi.")
            rec = {**dict.fromkeys(KEYS), "programme_id": pid, "status": "draft", "created": day, "note": ""}
        if change(rec) is False:
            return
        rec["updated"] = day
        _check(rec, known)
        all_[pid] = rec
        FILE.write(all_)


def _rank(rec):
    return STATUSES.index(rec["status"])


def _sent(rec, day):
    delay = PROGS[rec["programme_id"]].get("response_delay_days")
    rec["sent_date"] = day.isoformat()
    rec["expected_response_date"] = (day + timedelta(days=delay)).isoformat() if delay else None


def _reopened(rec):
    """Un nouvel envoi après un refus ou une demande de documents recommence l'attente."""
    if rec["status"] == "answered" and rec["outcome"] != "accepted":
        rec.update(status="dossier_ready", outcome=None, receipt_number=None)


# ---------------------------------------------------------------- événements de l'application
def pursued(pid, today=None):
    """Programme retenu : un brouillon, s'il n'a pas encore de fiche."""
    _update(pid, lambda rec: rec["updated"] is None, today=today, create=True)


def dossier_built(pid, today=None):
    def change(rec):
        if _rank(rec) >= STATUSES.index("dossier_ready"):
            return False
        rec["status"] = "dossier_ready"
    _update(pid, change, today=today, create=True)


def emailed(pid, today=None):
    def change(rec):
        _reopened(rec)
        if _rank(rec) >= STATUSES.index("sent"):
            return False
        rec["status"] = "sent"
        _sent(rec, today or date.today())
    _update(pid, change, today=today, create=True)


def submitted(pid, receipt_number, known=None, today=None):
    """L'agent a déposé la demande et le portail a rendu un récépissé."""
    def change(rec):
        _reopened(rec)
        if rec["status"] == "answered" or rec["receipt_number"] == receipt_number:
            return False
        rec.update(status="receipt_received", receipt_number=receipt_number)
        _sent(rec, today or date.today())
    _update(pid, change, known, today, create=True)


def note_event(fn, *args):
    """Le suivi accompagne le travail, il ne le bloque jamais : un échec est journalisé, sans son contenu."""
    try:
        fn(*args)
    except (ServiceError, OSError) as e:
        log.warning("suivi non mis à jour (%s, %s)", fn.__name__, type(e).__name__)


def follow(ss, deliveries=()):
    """Relève ce qui s'est passé dans la session. Chaque événement compte une fois : une fiche supprimée ne revient pas toute seule."""
    seen = ss.setdefault("tracked", set())

    def once(key, fn, *args):
        if key not in seen:
            seen.add(key)
            note_event(fn, *args)
    for pid in ss.get("sel_programs", []):
        once(("pursued", pid), pursued, pid)
    for d in deliveries:
        if d["status"] in ("sent", "sent_smtp"):
            for pid in d["program_ids"]:
                once(("mail", d["request_id"], pid), emailed, pid)
    for pid, job in (ss.get("sub_job") or {}).items():
        res = sjob.state(job).get("result") or {}
        if res.get("status") == "submitted" and res.get("reference"):
            once(("receipt", pid, res["reference"]), submitted, pid, res["reference"], known_identity(ss))


# ---------------------------------------------------------------- gestes de la personne
def mark_sent(pid, day=None, today=None):
    """Dossier remis hors de l'application (guichet, banque), ou date d'envoi corrigée."""
    today = today or date.today()
    when = _iso(day) if day else today
    if when is None or when > today or when.year < 2000:
        raise ServiceError("La date d'envoi n'est pas valide : elle ne peut pas être dans le futur.")

    def change(rec):
        _reopened(rec)
        if rec["status"] == "answered":
            raise ServiceError("Cette demande a déjà été acceptée.")
        if _rank(rec) < STATUSES.index("sent"):
            rec["status"] = "sent"
        _sent(rec, when)
    _update(pid, change, today=today)


def _need_sent(rec):
    if not rec["sent_date"]:
        raise ServiceError("Marquez d'abord la demande comme envoyée.")


def set_receipt(pid, number, known=None, today=None):
    def change(rec):
        _need_sent(rec)
        rec["receipt_number"] = str(number or "").strip()
        if rec["status"] == "sent":
            rec["status"] = "receipt_received"
    _update(pid, change, known, today)


def set_answer(pid, outcome, today=None):
    """La réponse de l'organisme ; vide pour annuler une réponse saisie par erreur."""
    if outcome and outcome not in OUTCOMES:
        raise ServiceError("Réponse non valide.")

    def change(rec):
        _need_sent(rec)
        if outcome:
            rec.update(status="answered", outcome=outcome)
        elif rec["status"] == "answered":
            rec.update(status="receipt_received" if rec["receipt_number"] else "sent", outcome=None)
        else:
            return False
    _update(pid, change, today=today)


def set_note(pid, text, known=None, today=None):
    _update(pid, lambda rec: rec.update(note=str(text or "").strip()), known, today)


def delete(pid):
    with FILE.lock:
        all_ = _load()
        if all_.pop(pid, None) is None:
            raise ServiceError("Cette demande n'est pas dans le suivi.")
        FILE.write(all_) if all_ else FILE.clear()


def delete_all():
    FILE.clear()


# ---------------------------------------------------------------- vue
def follow_up(rec):
    """Un message de relance à copier. Le nom reste à compléter par la personne : le suivi ne le connaît pas."""
    fr = lambda d: _iso(d).strftime("%d/%m/%Y")
    ref = f" (récépissé n° {rec['receipt_number']})" if rec["receipt_number"] else ""
    return (f"Objet : Relance - demande {pname(rec['programme_id'])}\n\nMadame, Monsieur,\n\nJ'ai déposé le {fr(rec['sent_date'])} une demande au titre du programme "
            f"{pname(rec['programme_id'])}{ref}. Une réponse était attendue pour le {fr(rec['expected_response_date'])} et, sauf erreur de ma part, je ne l'ai pas reçue.\n\n"
            "Pourriez-vous m'indiquer où en est l'étude de mon dossier et si un document complémentaire est nécessaire ?\n\n"
            "Je vous remercie et vous prie d'agréer, Madame, Monsieur, mes salutations distinguées.\n\n[Votre nom et vos coordonnées]")


def current(rec, today=None):
    """La fiche telle qu'elle est aujourd'hui : « récépissé reçu » devient « en attente » dès le lendemain ; prochaine action et retard s'en déduisent."""
    today = today or date.today()
    status = "waiting" if rec["status"] == "receipt_received" and _iso(rec["updated"]) < today else rec["status"]
    due = _iso(rec["expected_response_date"])
    overdue = bool(due and status in ("sent", "receipt_received", "waiting") and today >= due)
    return {**rec, "status": status, "overdue": overdue, "next_action": NEXT["overdue" if overdue else rec["outcome"] or status]}


def view(today=None):
    items = []
    for rec in sorted(_load().values(), key=lambda r: (r["updated"], r["programme_id"]), reverse=True):
        r = current(rec, today)
        items.append({**r, "name": pname(r["programme_id"]), "status_label": LABELS[r["status"]], "outcome_label": OUTCOMES.get(r["outcome"], ""),
                      "has_delay": bool(PROGS[r["programme_id"]].get("response_delay_days")), "follow_up": follow_up(r) if r["overdue"] else ""})
    return {"applications": items, "outcomes": [{"value": k, "label": v} for k, v in OUTCOMES.items()], "note_max": NOTE_MAX}


def export(today=None):
    return {"exported_on": (today or date.today()).isoformat(), "applications": [current(r, today) for r in _load().values()]}
