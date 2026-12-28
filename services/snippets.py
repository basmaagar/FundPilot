"""Textes réutilisables : validés une fois, repris dans le dossier des autres programmes. Gardés seulement si la personne le demande, dans
data/textes.json (FUNDPILOT_SNIPPETS). Un texte repris n'est plus envoyé au modèle."""
import re
from datetime import date

from dossier import cv as cvmod
from dossier import fields as dfields

from . import ServiceError
from .local import JsonFile, has_id_number, personal_data

FILE = JsonFile("FUNDPILOT_SNIPPETS", "data/textes.json")
KINDS = {"project_description": "Description du projet", "cv_profile": "Profil du CV", "activity_summary": "Résumé de l'activité de l'entreprise"}
FIELDS = {"project_summary": "project_description", "company_history": "activity_summary"}         # champ de la fiche -> sorte de texte
MAX = 1500                                                 # comme un champ de la fiche


def tidy(text):
    return re.sub(r"\s+", " ", str(text or "")).strip(" ;,-\u2022")


def _load():
    return {k: v for k, v in FILE.read().items() if k in KINDS and isinstance(v, dict) and isinstance(v.get("text"), str) and isinstance(v.get("saved_on"), str)}


def texts():
    return {k: v["text"] for k, v in _load().items()}


def _kind(kind):
    if kind not in KINDS:
        raise ServiceError("Texte inconnu.")


def save(kind, text, known=None, confirm=False, today=None):
    """-> les avertissements. S'il y en a et que `confirm` est faux, rien n'est enregistré."""
    _kind(kind)
    text = tidy(text)
    if len(text) < 10:
        raise ServiceError("Ce texte est trop court pour être réutilisé.")
    if len(text) > MAX:
        raise ServiceError(f"Ce texte dépasse {MAX} caractères.")
    if has_id_number(text, known):
        raise ServiceError("Ce texte contient un numéro de CIN ou un numéro qui y ressemble : retirez-le. Rien n'a été enregistré.")
    found = personal_data(text, known)
    if found and not confirm:
        return found
    with FILE.lock:
        FILE.write({**_load(), kind: {"text": text, "saved_on": (today or date.today()).isoformat()}})
    return []


def delete(kind):
    _kind(kind)
    with FILE.lock:
        all_ = _load()
        all_.pop(kind, None)
        FILE.write(all_) if all_ else FILE.clear()


def delete_all():
    FILE.clear()


def export(today=None):
    return {"exported_on": (today or date.today()).isoformat(), "snippets": [{"kind": k, "label": KINDS[k], **v} for k, v in _load().items()]}


# ---------------------------------------------------------------- reprise dans un dossier
def value(record, kind):
    """Le texte du dossier qui correspond à cette sorte."""
    if kind == "cv_profile":
        return cvmod.normalize(record.get("cv"))["profile"]
    field = next(f for f, k in FIELDS.items() if k == kind)
    return str(record[field]) if dfields.has(record, field) else ""


def proposals(record):
    """{sorte: texte validé} pour ce que ce dossier ne contient pas encore."""
    return {k: t for k, t in texts().items() if not value(record, k)}


def view(records):
    """Le panneau : chaque sorte, le texte gardé et celui des dossiers en cours."""
    kept = _load()
    return [{"kind": k, "label": lab, "text": kept.get(k, {}).get("text", ""), "saved_on": kept.get(k, {}).get("saved_on", ""),
             "current": next((v for v in (value(r, k) for r in records) if v), "")} for k, lab in KINDS.items()]
