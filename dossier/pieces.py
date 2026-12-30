"""Supporting documents (pièces justificatives) the applicant has to bring: which ones a programme asks for, whether a file is acceptable,
what is still missing, and how the files are named in the pack that is sent.

Nothing here blocks anything: a missing piece is shown, listed in the report and in the annex index, and the dossier can still be built and sent."""
import io
import re
import unicodedata
import zipfile

from kb import documents as kbdocs
from storage.base import StoreError
from storage.images import nettoyer

from . import templates

MAX_BYTES = 10 * 1024 * 1024
MAGIC = {"pdf": (b"%PDF",), "png": (b"\x89PNG\r\n\x1a\n",), "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",)}
ACCEPTED = tuple(MAGIC)
# pieces that FundPilot cannot write, whatever the programme: the applicant brings them
HELP = {
    "cin_copy": "Recto-verso, lisible. Votre vérification d'identité reste locale : ce fichier n'est joint que si vous le déposez ici.",
    "rc_extract": "Modèle 7 / J récent, ou certificat négatif si l'entreprise est en cours de création.",
    "quotes_proforma": "Un devis ou une facture pro forma par poste d'investissement.",
    "tax_compliance_certificate": "Datée de moins de 6 mois.",
    "bank_statements": "Les 6 derniers mois.",
}


def needed(program, profile=None):
    """-> [{'id', 'label', 'required' (True / False), 'confidence', 'help'}] for the pieces the applicant brings, in the programme's order."""
    out = []
    for d in kbdocs.resolve(program, profile or {}):
        if d["id"] in templates.FILENAMES or d.get("made_by") != "applicant":
            continue
        out.append({"id": d["id"], "label": d["label_fr"], "required": bool(d.get("required")), "confidence": d["confidence"], "help": HELP.get(d["id"], "")})
    order = {"official": 0, "partner_or_secondary": 1, "typical": 2}
    return sorted(out, key=lambda p: (not p["required"], order.get(p["confidence"], 3)))          # required first, then by how sure we are (stable)


def check(name, data):
    """-> (ok, message, extension). Type by extension AND content, size, not empty."""
    ext = (name.rsplit(".", 1)[-1] if "." in name else "").lower()
    if ext not in ACCEPTED:
        return False, "Format non accepté : utilisez un PDF, un PNG ou un JPEG.", ext
    if not data:
        return False, "Le fichier est vide.", ext
    if len(data) > MAX_BYTES:
        return False, f"Le fichier dépasse {MAX_BYTES // (1024 * 1024)} Mo.", ext
    if not any(data.startswith(m) for m in MAGIC[ext]):
        return False, "Le contenu ne correspond pas à l'extension du fichier.", ext
    return True, "", "jpg" if ext == "jpeg" else ext


def clean_name(name, limit=80):
    """The name to show: no folder (either slash), no control or direction character, no reserved one, never hidden, not endless."""
    s = unicodedata.normalize("NFC", str(name or "")).replace("\\", "/").rsplit("/", 1)[-1]
    s = "".join(c for c in s if unicodedata.category(c)[0] != "C" and c not in '<>:"|?*').rstrip(" .").lstrip(" ")
    stem, dot, ext = s.rpartition(".")
    if not dot:
        return s[:limit] or "fichier"
    return (stem.strip(" .")[:limit - len(ext) - 1] or "fichier") + "." + ext if len(ext) < 10 else s[:limit]


def receive(name, data, docx=False):
    """What every uploaded piece goes through before it is kept: -> (ok, message, clean name, clean bytes). Images lose their metadata.
    docx: a Word file is accepted too (answer to a question of the deposit agent)."""
    name = clean_name(name)
    if docx and name.lower().endswith(".docx"):
        ok = len(data) <= MAX_BYTES and zipfile.is_zipfile(io.BytesIO(data))
        return ok, "" if ok else "Ce fichier n'est pas un document Word valide de 10 Mo au plus.", name, data
    ok, why, ext = check(name, data)
    if ok and ext != "pdf":
        try:
            data = nettoyer(data, MAX_BYTES)[0]
        except StoreError as e:
            ok, why = False, "L'image est trop grande : 60 millions de pixels au plus." if "too large" in str(e) else "L'image est illisible ou abîmée."
    return ok, why, name, data


def slug(text, limit=40):
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    if len(s) > limit:                                       # des mots entiers : « ..._associes », pas « ..._associes_porte »
        s = s[:limit + 1].rpartition("_")[0] or s[:limit]
    return s or "piece"


def numbered(needs, provided):
    """provided: {piece id: (original name, bytes)} -> {piece id: (pack file name, bytes)}, numbered in the programme's order (P01_..., P02_...)."""
    out = {}
    for n, p in enumerate(needs, 1):
        if p["id"] in provided:
            name, data = provided[p["id"]]
            ext = check(name, data)[2] or "pdf"
            out[p["id"]] = (f"P{n:02d}_{slug(p['label'])}.{ext}", data)
    return out


def status(needs, provided):
    """-> {'total', 'provided', 'missing_required': [labels], 'missing_optional': [labels], 'ratio'} ('ratio' = provided / total, for a progress bar)."""
    have = [p for p in needs if p["id"] in provided]
    req = [p for p in needs if p["required"]]
    miss_req = [p["label"] for p in req if p["id"] not in provided]
    miss_opt = [p["label"] for p in needs if not p["required"] and p["id"] not in provided]
    return {"total": len(needs), "provided": len(have), "missing_required": miss_req, "missing_optional": miss_opt,
            "ratio": (len(have) / len(needs)) if needs else 1.0}


def for_documents(needs, provided):
    """The annex list for the documents: [{'label', 'required', 'provided', 'file'}]."""
    named = numbered(needs, provided)
    return [{"label": p["label"], "required": p["required"], "provided": p["id"] in provided, "file": named[p["id"]][0] if p["id"] in named else None} for p in needs]
