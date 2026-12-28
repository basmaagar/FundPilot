"""Ce qui est gardé d'une session à l'autre (suivi, textes réutilisables) : un petit fichier JSON par sujet dans data/, et le contrôle qui
refuse toute donnée d'identité avant l'écriture. Rien ne quitte l'ordinateur."""
import json
import logging
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

log = logging.getLogger("fundpilot")


class JsonFile:
    """Un dictionnaire JSON sur disque. `env` : la variable d'environnement qui change son emplacement."""

    def __init__(self, env, default):
        self.env, self.default, self.lock = env, default, threading.RLock()

    @property
    def path(self):
        return Path(os.environ.get(self.env) or self.default)

    @property
    def _aside(self):
        return self.path.with_name(self.path.name + ".illisible")

    def read(self):
        with self.lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except FileNotFoundError:
                return {}
            except ValueError:
                pass
            log.warning("%s est illisible : mis de côté", self.path.name)      # jamais écrasé en silence
            os.replace(self.path, self._aside)
            return {}

    def write(self, data):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            for left in range(9, -1, -1):
                try:
                    return os.replace(tmp, self.path)
                except PermissionError:                     # Windows : un antivirus ou OneDrive tient le fichier un instant
                    if not left:
                        raise
                    time.sleep(0.05)

    def clear(self):
        with self.lock:
            for p in (self.path, self._aside):
                p.unlink(missing_ok=True)


# ---------------------------------------------------------------- données d'identité
CIN = re.compile(r"(?<![A-Za-z0-9])(?![Dd][Hh])(?:[A-Za-z]{1,2}|[A-Z]{1,2}[ .\-])\d{5,7}(?![A-Za-z0-9])", re.ASCII)
MRZ = re.compile(r"[A-Z0-9]<{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+|00)?(?:212[\s.\-]?(?:\(0\))?|0)[5-8](?:[\s.\-]?\d){8}(?!\d)")
LONG_NUMBER = re.compile(r"(?<!\d)\d{9,}(?!\d)")
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.\w{2,}")
NAMED = re.compile(r"(?:\b(?:M\.|Mr\.?|Mme\.?|Mlle\.?|Monsieur|Madame|Mademoiselle)|\b[Jj]e m['’]appelle|\b[Jj]e suis)\s+[A-ZÀ-Ý][\w'’-]+")


def plain(text):
    t = unicodedata.normalize("NFKD", str(text or "")).lower()
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in t if not unicodedata.combining(c))))


def known_identity(ss):
    """Ce que la session sait de la personne : {sorte: [valeurs]}. Sert seulement à comparer ; rien n'en est gardé."""
    c = ss.get("confirmed") or {}
    out = {"cin": [c.get("cin_number"), c.get("card_number"), c.get("civil_status_number")],
           "name": [c.get(k) for k in ("last_name", "first_name", "father_name", "mother_name")],
           "address": str(c.get("address") or "").split(",")}
    out["phone"], out["email"] = [], []
    for d in (ss.get("dossiers") or {}).values():
        rec = d.get("record") or {}
        out["phone"].append(rec.get("phone"))
        out["email"].append(rec.get("email"))
    return {k: [str(v) for v in vals if v] for k, vals in out.items()}


def has_id_number(text, known=None):
    """Un numéro de CIN, une ligne de lecture optique ou un long numéro personnel (pas un téléphone)."""
    text = str(text or "")
    if CIN.search(text) or MRZ.search(text) or LONG_NUMBER.search(PHONE.sub(" ", text)):
        return True
    glued = plain(text).replace(" ", "")
    return any(len(n) >= 5 and n in glued for n in (plain(v).replace(" ", "") for v in (known or {}).get("cin", [])))


def personal_data(text, known=None):
    """Les données personnelles reconnues dans un texte, en français : « un nom », « un numéro de téléphone »..."""
    text, known, flat = str(text or ""), known or {}, f" {plain(text)} "
    digits = re.sub(r"\D", "", text)
    seen = lambda kind, size: any(len(plain(v)) >= size and f" {plain(v)} " in flat for v in known.get(kind, []))
    out = []
    if NAMED.search(text) or seen("name", 3):
        out.append("un nom de personne")
    if PHONE.search(text) or any(len(n) >= 9 and n in digits for n in (re.sub(r"\D", "", v) for v in known.get("phone", []))):
        out.append("un numéro de téléphone")
    if EMAIL.search(text) or any(v.lower() in text.lower() for v in known.get("email", [])):
        out.append("une adresse e-mail")
    if any(" " in plain(v) and f" {plain(v)} " in flat for v in known.get("address", [])):
        out.append("une adresse")
    return out
