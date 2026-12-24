"""The dossier agent: fills the project record (upload OR interview), drafts the narrative, checks everything, builds the Word files.

Design rules (same as the rest of FundPilot):
 - numbers are computed by finance.py, never by the model;
 - the model only (a) extracts fields from an uploaded plan and (b) rephrases narrative sections from given facts;
 - everything the model returns is validated (numeric grounding on extraction, a checker on drafted text) and a deterministic
   fallback exists for every model call, so the dossier is always buildable without an AI key."""
import json
import re
import unicodedata
import zipfile
from io import BytesIO

from . import fields as F
from . import formal as formalmod
from . import programs, prose, templates
from .docx_writer import Docx
from .finance import fmt, numbers_in

MAX_UPLOAD = 10 * 1024 * 1024
DOC_SECTIONS = {"business_plan": ["resume", "projet", "marche", "strategie", "organisation", "risques"],
                "feasibility_study": ["marche", "organisation", "risques"]}


class UploadError(Exception):
    pass


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s).lower())
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", "".join(c for c in s if not unicodedata.combining(c)))).strip()


# ------------------------------------------------------------------------------------------------------ reading uploads
def read_upload(name, data):
    """Text of an uploaded .txt/.md/.docx (stdlib) or .pdf (needs pypdf). Table rows come out as 'cell : cell'."""
    if len(data) > MAX_UPLOAD:
        raise UploadError("Fichier trop volumineux (10 Mo maximum).")
    ext = (name or "").lower().rsplit(".", 1)[-1]
    if ext in ("txt", "md"):
        return data.decode("utf-8", errors="replace")
    if ext == "docx":
        return _docx_text(data)
    if ext == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise UploadError("Pour lire un PDF, installez pypdf (pip install pypdf), ou envoyez un fichier Word ou texte.")
        try:
            return "\n".join((p.extract_text() or "") for p in PdfReader(BytesIO(data)).pages)
        except Exception:
            raise UploadError("Impossible de lire ce PDF (protégé ou scanné ?). Essayez un fichier Word.")
    raise UploadError("Format non pris en charge : utilisez .docx, .pdf, .txt ou .md.")


def _docx_text(data):
    import xml.etree.ElementTree as ET
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 30 * 1024 * 1024:
                raise UploadError("Document trop volumineux.")
            xml = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        raise UploadError("Ce fichier n'est pas un document Word valide.")
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        raise UploadError("Document refusé (contenu XML non autorisé).")
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ET.fromstring(xml)
    txt = lambda p: "".join(t.text or "" for t in p.iter(w + "t"))
    lines = []
    for el in root.find(w + "body"):
        if el.tag == w + "p":
            lines.append(txt(el))
        elif el.tag == w + "tbl":
            for tr in el.iter(w + "tr"):
                cells = [" ".join(txt(p) for p in tc.iter(w + "p")).strip() for tc in tr.findall(w + "tc")]
                lines.append(" : ".join(c for c in cells if c))
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------------ extraction
ALIASES = {"revenue_year1_mad": ["chiffre d affaires annee 1"], "amount_requested_mad": ["credit demande", "credit bancaire sollicite", "credit sollicite"],
           "own_contribution_mad": ["apport personnel"], "company_name": ["denomination", "raison sociale"], "city": ["ville d implantation", "siege", "ville"],
           "start_date": ["demarrage prevu", "demarrage"], "project_title": ["intitule du projet", "titre du projet"], "phone": ["telephone", "tel"],
           "email": ["e mail", "adresse e mail", "courriel"], "loan_duration_months": ["duree du credit", "duree"], "jobs_to_create": ["emplois crees", "emplois a creer"],
           "salaries_monthly_mad": ["salaires et charges mensuel", "salaires mensuels"], "premises": ["local"], "cogs_pct": ["cout des ventes"],
           "other_fixed_costs_year_mad": ["autres charges fixes annee 1", "autres charges fixes annuelles"], "employees_current": ["effectif actuel", "effectif"]}


def _numbers(text):
    out = set()
    for m in re.finditer(r"\d[\d\s .,]*\d|\d", text or ""):
        n = F.to_number(m.group(0))
        if n is not None:
            out.add(round(n, 2))
            out.add(round(n))
    return out


def _grounded(key, value, source_text, nums):
    """A value may only come from the text: numbers must appear in it; text values must share most of their content words."""
    kind = F.BY_KEY[key]["kind"]
    if kind in ("number", "pct", "int"):
        return round(float(value), 2) in nums or round(float(value)) in nums or float(value) / 1_000_000 in {round(n / 1_000_000, 6) for n in nums}
    if kind == "items":
        return all(it["amount_mad"] in nums for it in value)
    words = [w for w in _norm(value).split() if len(w) > 3]
    src = _norm(source_text)
    return not words or sum(w in src for w in words) / len(words) >= 0.6


def _offline_extract(text):
    """Label-based extraction ('Label : value' lines, as in FundPilot's own documents and many business plans)."""
    pairs = {}
    for line in text.splitlines():
        if " : " in line or ":" in line:
            k, _, v = line.partition(" : " if " : " in line else ":")
            if v.strip():
                pairs.setdefault(_norm(k), v.strip())
    found = {}
    for key, spec in F.BY_KEY.items():
        labels = [_norm(spec["label"])] + ALIASES.get(key, [])
        for lab in labels:
            if lab in pairs:
                found[key] = pairs[lab]
                break
    items, active = [], False
    for line in text.splitlines():
        n = _norm(line)
        if re.fullmatch(r"(\d+ )?(plan d investissement|investissements?|emplois( besoins)?)", n):
            active = True
            continue
        if active:
            if n.startswith(("total", "besoin en fonds")) or re.match(r"^\d+ ", n):
                active = False
                continue
            m = re.match(r"^(.*?)\s*:\s*([\d][\d\s.,]*)\s*(?:mad|dh)?$", line.strip())
            if m and F.to_number(m.group(2)) is not None and F.to_number(m.group(2)) > 0:
                items.append({"label": m.group(1).strip(), "amount_mad": round(F.to_number(m.group(2)))})
    if items:
        found["investment_items"] = items
    return found


def extract_from_text(text, llm=None):
    """-> (record fields found, rejected: {key: reason}). Only grounded values are kept."""
    text = (text or "")[:60000]
    raw = None
    if llm is not None and getattr(llm, "available", False):
        spec = "\n".join(f'- {k} ({s["kind"]}): {s["label"]}' for k, s in F.BY_KEY.items())
        raw = llm.extract("Extrais du business plan ci-dessous les informations demandées. Réponds en JSON {clé: valeur}. "
                          "N'inclus une clé que si l'information est EXPLICITEMENT dans le texte ; n'invente rien. Montants en dirhams (nombres). "
                          "investment_items = liste de {label, amount_mad}.\nCLÉS:\n" + spec + "\n\nTEXTE:\n" + text,
                          system="Tu extrais des données d'un document, sans rien inventer.")
    if not raw:
        raw = _offline_extract(text)
    nums, rec, rejected = _numbers(text), {}, {}
    for key, val in raw.items():
        if key not in F.BY_KEY:
            continue
        v, why = F.coerce(key, val)
        if v is None:
            rejected[key] = why
        elif not _grounded(key, v, text, nums):
            rejected[key] = "valeur absente du document"
        else:
            rec[key] = v
    return rec, rejected


# ------------------------------------------------------------------------------------------------------ the session object
class Dossier:
    """State of one dossier: chosen documents, the record, how it was filled. JSON-serialisable via to_dict/from_dict."""

    def __init__(self, doc_ids, record=None, source="interview", skipped=None):
        self.doc_ids, self.record, self.source = list(doc_ids), dict(record or {}), source
        self.skipped = list(skipped or [])
        self.rejected = {}

    def to_dict(self):
        return {"doc_ids": self.doc_ids, "record": self.record, "source": self.source, "skipped": self.skipped}

    @classmethod
    def from_dict(cls, d):
        return cls(d["doc_ids"], d.get("record"), d.get("source", "interview"), d.get("skipped"))

    def load_upload(self, name, data, llm=None):
        """Fill the record from an uploaded plan. Existing answers are kept. Returns a short French summary."""
        rec, self.rejected = extract_from_text(read_upload(name, data), llm)
        added = [k for k in rec if not F.has(self.record, k)]
        for k in added:
            self.record[k] = rec[k]
        self.source = "upload" if added else self.source
        left = self.missing()
        return (f"J'ai repris {len(added)} information(s) de votre document. " +
                (f"Il me reste {len(left)} question(s)." if left else "Rien d'autre à demander pour les documents choisis."))

    def missing(self, include_optional=False):
        rec = dict(self.record, _skipped=self.skipped)
        return F.needed(self.doc_ids, rec, include_optional)

    def question(self):
        m = self.missing()
        return (m[0], F.BY_KEY[m[0]]["question"]) if m else (None, None)

    def answer(self, key, text):
        """Store one interview answer. -> (ok, message)."""
        v, skip = F.parse_answer(key, text)
        if skip:
            self.skipped.append(key)
            return True, "D'accord, je laisse ce point à compléter."
        if v is None:
            return False, "Je n'ai pas compris cette réponse : " + F.BY_KEY[key]["question"]
        self.record[key] = v
        return True, "Noté."


# ------------------------------------------------------------------------------------------------------ drafting + checker
FR_WORDS = {"le", "la", "les", "de", "des", "du", "et", "un", "une", "pour", "par", "dans", "en", "au", "aux", "sur", "est", "sont", "avec", "qui", "que", "à"}
EN_WORDS = {"the", "and", "of", "with", "is", "are", "for", "this", "that", "will", "our"}
SAFE_NUMBERS = {1, 2, 3, 4, 5, 12}


def allowed_numbers(ctx):
    rec, nums = ctx["record"], set(numbers_in(ctx["forecast"], ctx["record"]))
    for v in rec.values():
        if isinstance(v, str):
            nums |= _numbers(v)
    for s in ("promoter_name", "company"):
        nums |= _numbers(ctx.get(s, ""))
    return nums | SAFE_NUMBERS


def check_text(text, section, ctx):
    """List of problems; empty = accepted."""
    problems = []
    lo, hi = prose.SECTIONS[section]["words"]
    words = re.findall(r"[\wÀ-ÿ']+", text.lower())
    if not lo * 0.6 <= len(words) <= hi * 1.5:
        problems.append(f"longueur {len(words)} mots hors de la fourchette {lo}-{hi}")
    if words:
        fr, en = sum(w in FR_WORDS for w in words) / len(words), sum(w in EN_WORDS for w in words) / len(words)
        if fr < 0.08 or en > 0.02:
            problems.append("le texte n'est pas en français")
    allowed = allowed_numbers(ctx)
    bad = []
    for m in re.finditer(r"\d[\d\s .,]*\d|\d", text):
        n = F.to_number(m.group(0))
        if n is not None and not ({round(n), round(n, 1), round(n, 2)} & allowed):
            bad.append(m.group(0).strip())
    if bad:
        problems.append("nombres absents des faits : " + ", ".join(bad[:5]))
    if re.search(r"https?://|www\.|@", text) or "[" in text or "**" in text:
        problems.append("lien, adresse ou balisage interdit")
    return problems


def draft(section, ctx, llm, max_tries=2):
    """-> (text, origin) with origin 'model' or 'template'. The model sees only the facts of this section."""
    base = prose.fallback(section, ctx["record"], ctx)
    if llm is None or not getattr(llm, "available", False) or "[À compléter" in base:
        return base, "template"
    facts = prose.facts_for(section, ctx["record"], ctx.get("formal"))
    spec = prose.SECTIONS[section]
    feedback = ""
    for _ in range(max_tries):
        out = llm.write(f"Rédige en français la section « {spec['title']} » d'un dossier de financement, en un ou deux paragraphes de {spec['words'][0]} à {spec['words'][1]} mots, "
                        "ton professionnel et sobre. Utilise UNIQUEMENT les faits JSON ci-dessous : n'invente aucun chiffre, nom, date, client ou promesse ; "
                        "n'ajoute ni titre ni liste ni balisage.\nFAITS: " + json.dumps(facts, ensure_ascii=False) + feedback,
                        system="Tu es un conseiller qui rédige des dossiers de financement pour des très petites entreprises marocaines.")
        if not out:
            break
        problems = check_text(out, section, ctx)
        if not problems:
            return out.strip(), "model"
        feedback = "\nCorrige ces problèmes de ta version précédente : " + " ; ".join(problems)
    return base, "template"


# ------------------------------------------------------------------------------------------------------ report + build
def program_checks(ctx):
    """Findings tied to the program (size, ceilings, minimums from its terms), as (level, French text)."""
    out, fc = list(ctx["support"]["checks"]), ctx["forecast"]
    need = ctx["profile"].get("amount_needed_mdh")
    if need and fc["loan"] and abs(need * 1_000_000 - fc["loan"]) > 1:
        out.append(("info", f"Le montant annoncé au début ({fmt(need * 1_000_000)} MAD) diffère du crédit demandé ({fmt(fc['loan'])} MAD)."))
    if not ctx["identity"].get("cin_number"):
        out.append(("error", "L'identité n'est pas vérifiée : le nom, la date de naissance et l'adresse restent à compléter."))
    return out


def report(dossier, ctx, origins, review=()):
    """Per-document status and overall findings."""
    docs = []
    for d in dossier.doc_ids:
        miss = [F.BY_KEY[k]["label"] for k in F.NEEDED.get(d, []) if not F.has(dossier.record, k) and not F.BY_KEY[k]["optional"]]
        docs.append({"id": d, "file": templates.FILENAMES[d] + ".docx", "ready": not miss, "missing": miss, "text_origin": origins.get(d, "template")})
    findings = [(lvl, txt) for _, lvl, txt in ctx["forecast"]["flags"] if lvl != "info"] + program_checks(ctx)
    if review:
        findings.append(("warning", "Textes encore rédigés à la première personne, à reformuler dans les documents : " +
                         ", ".join(F.BY_KEY[k]["label"] for k in review if k in F.BY_KEY) + "."))
    ar = ctx["program"].get("application_requirements", {})
    filing = {"channel": ar.get("channel_note") or "", "steps": list(ar.get("steps_fr") or []),
              "forms": [f.get("name_fr") for f in ar.get("forms") or [] if f.get("name_fr")]}
    return {"documents": docs, "findings": findings, "filing": filing, "ready_count": sum(x["ready"] for x in docs), "total": len(docs),
            "blocking": any(l == "error" for l, _ in findings)}


def report_docx(rep, ctx):
    d = Docx("Rapport de préparation", header_text=f"Rapport de préparation - {ctx['company']}")
    d.title("Rapport de préparation", f"{ctx['company']} - programme {ctx['program']['name']}")
    d.p(f"{rep['ready_count']} document(s) sur {rep['total']} sont complets. Les autres contiennent des mentions « À compléter » à remplir avant le dépôt.")
    d.h("Documents")
    d.table([["Document", "État", "Éléments manquants"]] + [[x["file"], "complet" if x["ready"] else "à compléter", ", ".join(x["missing"]) or "-"] for x in rep["documents"]],
            widths=[0.36, 0.14, 0.5], size=18)
    d.h("Points d'attention")
    d.bullets([("**Erreur** : " if l == "error" else "") + t for l, t in rep["findings"]]) if rep["findings"] else d.p("Aucun point d'attention relevé par le calcul.")
    fl = rep.get("filing") or {}
    if fl.get("steps"):
        d.h("Comment déposer ce dossier")
        if fl.get("channel"):
            d.p(fl["channel"])
        d.numbered(fl["steps"], num_id=2)
    if fl.get("forms"):
        d.h("Formulaires officiels à vous procurer")
        d.bullets(fl["forms"])
    d.h("À savoir")
    d.bullets(["Ces documents sont des projets préparés avec FundPilot : relisez-les, corrigez-les et faites-les valider (par exemple par un expert-comptable ou un CRI) avant le dépôt.",
               "FundPilot ne dépose rien auprès de la banque ni de Tamwilcom : c'est la banque qui transmet la demande de garantie.",
               "Les conditions des programmes proviennent de sources bancaires et de presse, non confirmées par l'opérateur : à vérifier auprès de la banque."])
    return d


def build_all(dossier, program, identity, profile, llm=None, today=None):
    """-> {'files': {name: bytes}, 'report': dict}. Never raises for missing data: gaps become 'À compléter'."""
    formal_texts, forigin, review = formalmod.make_formal(dossier.record, llm)
    ctx = templates.make_context(dossier.record, program, identity, profile, today=today, formal_texts=formal_texts)
    narr, origins = {}, {}
    for d in dossier.doc_ids:
        for s in DOC_SECTIONS.get(d, []):
            if s not in narr:
                narr[s], origin = draft(s, ctx, llm)
                if origin == "model":
                    origins[d] = "model"
    ctx["narr"] = narr
    files = {templates.FILENAMES[d] + ".docx": templates.build(d, ctx).to_bytes() for d in dossier.doc_ids}
    rep = report(dossier, ctx, origins, review)
    rep["formal_origin"] = forigin
    files["Rapport_de_preparation.docx"] = report_docx(rep, ctx).to_bytes()
    return {"files": files, "report": rep}