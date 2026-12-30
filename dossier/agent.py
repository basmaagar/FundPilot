"""The dossier agent: fills the project record (upload OR interview), drafts the narrative, checks everything, builds the Word files.

Design rules (same as the rest of FundPilot):
 - numbers are computed by finance.py, never by the model;
 - the model only (a) extracts fields from an uploaded plan and (b) rephrases narrative sections from given facts;
 - everything the model returns is validated (numeric grounding on extraction, a checker on drafted text) and a deterministic
   fallback exists for every model call, so the dossier is always buildable without an AI key."""
import json
import hashlib
import re
import threading
from concurrent.futures import ThreadPoolExecutor
import unicodedata
import zipfile
from io import BytesIO

from . import controles
from . import cv as cvmod
from . import fields as F
from . import formal as formalmod
from . import finance, programs, prose, templates
from .docx_writer import Docx
from .finance import fmt, numbers_in

MAX_UPLOAD, MAX_PAGES = 10 * 1024 * 1024, 300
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
        if b"\0" in data or data[:4] in (b"%PDF", b"PK\x03\x04", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1"):
            raise UploadError("Ce fichier n'est pas du texte : son contenu ne correspond pas à son extension.")
        return data.decode("utf-8", errors="replace")
    if ext == "docx":
        return _docx_text(data)
    if ext == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise UploadError("Pour lire un PDF, installez pypdf (pip install pypdf), ou envoyez un fichier Word ou texte.")
        if b"%PDF" not in data[:1024]:
            raise UploadError("Ce fichier n'est pas un PDF : son contenu ne correspond pas à son extension.")
        try:
            return "\n".join((p.extract_text() or "") for p, _ in zip(PdfReader(BytesIO(data)).pages, range(MAX_PAGES)))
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


def _problems(text, section, ctx):
    """(what to tell the model, codes for the audit log); both empty = accepted."""
    codes = controles.controler(text, ctx)
    drafting = check_text(text, section, ctx)
    return drafting + controles.consignes(codes), codes or ([controles.REDACTION] if drafting else [])


def _refuse(ctx, section, codes):
    ctx.setdefault("refus", []).append((section, codes))


def draft(section, ctx, llm, max_tries=2):
    """-> (text, origin) with origin 'model' or 'template'. The model sees only the facts of this section."""
    base = prose.fallback(section, ctx["record"], ctx)
    if llm is None or not getattr(llm, "available", False) or "[À compléter" in base:
        return base, "template"
    facts = prose.facts_for(section, ctx["record"], ctx.get("formal"))
    spec = prose.SECTIONS[section]
    feedback, codes = "", []
    for _ in range(max_tries):
        out = llm.write(f"Rédige en français la section « {spec['title']} » d'un dossier de financement, en un ou deux paragraphes de {spec['words'][0]} à {spec['words'][1]} mots, "
                        "ton professionnel et sobre. Utilise UNIQUEMENT les faits JSON ci-dessous : n'invente aucun chiffre, nom, date, client ou promesse ; "
                        "n'ajoute ni titre ni liste ni balisage.\nFAITS: " + json.dumps(facts, ensure_ascii=False) + feedback,
                        system="Tu es un conseiller qui rédige des dossiers de financement pour des très petites entreprises marocaines.")
        if not out:
            break
        problems, codes = _problems(out, section, ctx)
        if not problems:
            return out.strip(), "model"
        feedback = "\nCorrige ces problèmes de ta version précédente : " + " ; ".join(problems)
    if codes:
        _refuse(ctx, section, codes)
    return base, "template"


_CACHE, _CACHE_LOCK = {}, threading.Lock()


def _cache_key(section, ctx):
    facts = prose.facts_for(section, ctx["record"], ctx.get("formal"))
    raw = json.dumps([section, facts, sorted(allowed_numbers(ctx))], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def draft_many(sections, ctx, llm, workers=4):
    """-> {section: (text, origin)}. One model call writes every section at once; each text goes through the same checker as before,
    and only the refused ones are written again, one by one, in parallel. Texts already written for the same facts come from a cache.
    Without a model, or when it fails, every section is the deterministic text."""
    out = {s: (prose.fallback(s, ctx["record"], ctx), "template") for s in sections}
    todo = [s for s in sections if "[À compléter" not in out[s][0]]
    if llm is None or not getattr(llm, "available", False) or not todo:
        return out
    keys = {s: _cache_key(s, ctx) for s in todo}
    with _CACHE_LOCK:
        for s in list(todo):
            if keys[s] in _CACHE and not controles.controler(_CACHE[keys[s]], ctx):
                out[s] = (_CACHE[keys[s]], "model")
                todo.remove(s)
    pending = list(todo)
    many = getattr(llm, "extract_many", None)
    if many and len(pending) > 1:
        spec = {s: {"titre": prose.SECTIONS[s]["title"], "mots": list(prose.SECTIONS[s]["words"]), "faits": prose.facts_for(s, ctx["record"], ctx.get("formal"))} for s in pending}
        got = many("Rédige en français chaque section d'un dossier de financement, en un ou deux paragraphes dont la longueur en mots est dans la fourchette « mots », "
                   "ton professionnel et sobre. Pour chaque section, utilise UNIQUEMENT ses faits : n'invente aucun chiffre, nom, date, client ou promesse ; "
                   "n'ajoute ni titre ni liste ni balisage. Réponds en JSON {clé de section: texte}.\nSECTIONS: " + json.dumps(spec, ensure_ascii=False),
                   system="Tu es un conseiller qui rédige des dossiers de financement pour des très petites entreprises marocaines.")
        if isinstance(got, dict):
            for s in list(pending):
                t = got.get(s)
                if isinstance(t, str) and t.strip() and not _problems(t, s, ctx)[0]:
                    out[s] = (t.strip(), "model")
                    pending.remove(s)
    if pending:                                                  # refused or not answered: one by one, in parallel
        with ThreadPoolExecutor(max_workers=min(workers, len(pending))) as ex:
            for s, res in zip(pending, ex.map(lambda x: draft(x, ctx, llm), pending)):
                out[s] = res
    with _CACHE_LOCK:
        for s in todo:
            if out[s][1] == "model":
                _CACHE[keys[s]] = out[s][0]
    return out


# ------------------------------------------------------------------------------------------------------ suggestions for missing texts
SUGGESTIBLE = {
    "competitors": "les principaux types de concurrents du marché visé (sans citer de marque ni de nom d'entreprise) et la façon dont le projet se distingue",
    "competitive_advantage": "l'avantage concurrentiel du projet, à partir de son offre",
    "sales_channels": "les canaux de vente cohérents avec l'offre et la clientèle",
    "marketing_plan": "des actions de communication simples et réalistes pour cette clientèle",
    "risks": "les principaux risques du projet (marché, approvisionnement, trésorerie, exécution) et une mesure de maîtrise pour chacun",
    "market_notes": "ce que l'on peut dire du marché de façon prudente, sans aucun chiffre ni source inventés",
}
SUGGEST_BASE = ["project_title", "project_summary", "need_problem", "offer", "target_customers", "city", "premises"]


def suggest_texts(record, keys, llm):
    """Proposals for text fields the person left empty, written ONLY from what the record already says. -> {key: text}.
    They are shown as proposals to read, edit and accept: nothing is stored until the person accepts. Without a model: {}."""
    keys = [k for k in keys if k in SUGGESTIBLE and not F.has(record, k)]
    if not keys or llm is None or not getattr(llm, "available", False) or not F.has(record, "project_summary"):
        return {}
    facts = {k: record[k] for k in SUGGEST_BASE if F.has(record, k)}
    many = getattr(llm, "extract_many", None) or llm.extract
    got = many("Voici les faits connus d'un projet : " + json.dumps(facts, ensure_ascii=False) + "\nPropose, en français, à la première personne du porteur de projet, "
               "un court texte (deux ou trois phrases) pour chacune de ces rubriques :\n" + "\n".join(f"- {k} : {SUGGESTIBLE[k]}" for k in keys) +
               "\nRègles strictes : n'utilise que les faits ci-dessus et des idées générales ; n'invente aucun chiffre, nom propre, client, date ni promesse ; "
               "pas de liste ni de balisage. Réponds en JSON {clé: texte}.", system="Tu aides un porteur de projet à formuler ce qu'il n'a pas encore écrit. Il relira et corrigera.")
    out, known = {}, _numbers(" ".join(str(v) for v in record.values() if isinstance(v, str)))
    for k in keys:
        t = (got or {}).get(k) if isinstance(got, dict) else None
        if not isinstance(t, str) or not 40 <= len(t.strip()) <= 700:
            continue
        nums = {round(F.to_number(m.group(0)) or -1) for m in re.finditer(r"\d[\d\s .,]*\d|\d", t)}
        if nums - known - SAFE_NUMBERS or re.search(r"https?://|www\.|@|\[|\*\*", t) or controles.promesse(t) or controles.personnels(t, record):
            continue
        out[k] = t.strip()
    return out


def derive_from_profile(record, profile):
    """Facts the programme answers already hold (legal form, sector) that the dossier would otherwise ask again. -> {field: value} for empty fields only."""
    out = {}
    form = templates.LEGAL.get((profile or {}).get("legal_status"))
    if form and not F.has(record, "legal_form"):
        out["legal_form"] = form
    sector = (profile or {}).get("sector")
    if sector and not F.has(record, "sector"):
        out["sector"] = str(sector).replace("_", " ")
    return out


def balance_options(record):
    """When the financing plan does not balance: two exact corrections -> [{'label', 'key', 'value'}] ([] if it balances or cannot be computed)."""
    fc = finance.compute(record) if F.has(record, "investment_items") else None
    if not fc or abs(fc["gap"]) <= 1:
        return []
    gap = round(fc["gap"])
    opts = [{"label": f"Porter l'apport personnel à {fmt(fc['own'] + gap)} MAD", "key": "own_contribution_mad", "value": fc["own"] + gap}]
    if fc["loan"] + gap > 0:
        opts.append({"label": f"Porter le crédit demandé à {fmt(fc['loan'] + gap)} MAD", "key": "amount_requested_mad", "value": fc["loan"] + gap})
    return [o for o in opts if o["value"] >= 0]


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
        miss = [F.BY_KEY[k]["label"] for k in F.NEEDED.get(d, []) if not templates.known(ctx, k) and not F.BY_KEY[k]["optional"]]
        docs.append({"id": d, "file": templates.FILENAMES[d] + ".docx", "ready": not miss, "missing": miss, "text_origin": origins.get(d, "template")})
    findings = [(lvl, txt) for _, lvl, txt in ctx["forecast"]["flags"] if lvl != "info"] + program_checks(ctx)
    if review:
        findings.append(("warning", "Textes encore rédigés à la première personne, à reformuler dans les documents : " +
                         ", ".join(F.BY_KEY[k]["label"] for k in review if k in F.BY_KEY) + "."))
    pcs = ctx.get("pieces") or []
    lack = [x["label"] for x in pcs if not x["provided"] and x["required"]]
    if lack:
        findings.append(("warning", "Pièces obligatoires pas encore jointes : " + " ; ".join(lack) + ". Cela n'empêche pas de préparer le dossier."))
    ar = ctx["program"].get("application_requirements", {})
    filing = {"channel": ar.get("channel_note") or "", "steps": list(ar.get("steps_fr") or []),
              "forms": [f.get("name_fr") for f in ar.get("forms") or [] if f.get("name_fr")]}
    return {"documents": docs, "findings": findings, "filing": filing, "pieces": pcs, "ready_count": sum(x["ready"] for x in docs), "total": len(docs),
            "blocking": any(l == "error" for l, _ in findings)}


def report_docx(rep, ctx):
    d = Docx("Rapport de préparation", header_text=f"Rapport de préparation - {ctx['company']}")
    d.title("Rapport de préparation", f"{ctx['company']} - programme {ctx['program']['name']}")
    d.p(f"{rep['ready_count']} document(s) sur {rep['total']} sont complets. Les autres contiennent des mentions « À compléter » à remplir avant le dépôt.")
    d.h("Documents")
    d.table([["Document", "État", "Éléments manquants"]] + [[x["file"], "complet" if x["ready"] else "à compléter", ", ".join(x["missing"]) or "-"] for x in rep["documents"]],
            widths=[0.36, 0.14, 0.5], size=18)
    if rep.get("pieces"):
        d.h("Pièces justificatives")
        d.table([["Pièce", "État", "Fichier"]] + [[x["label"], "jointe" if x["provided"] else "à fournir", x["file"] or "-"] for x in rep["pieces"]], widths=[0.58, 0.14, 0.28], size=17)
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


def contexte_revise(ctx, textes):
    """The same context with other drafted texts (revue/): {section: text}, « profil » being the CV profile. The original is left untouched."""
    rec = ctx["record"]
    if "profil" in textes:
        rec = {**rec, "cv": {**(rec.get("cv") or {}), "profile": textes["profil"]}}
    return {**ctx, "record": rec, "narr": {**ctx["narr"], **{s: t for s, t in textes.items() if s != "profil"}}}


def fichiers(ctx, doc_ids, avant=lambda i, d: None):
    """{name: bytes} of these documents, without any model call."""
    files = {}
    for i, d in enumerate(doc_ids):
        avant(i, d)
        files[templates.FILENAMES[d] + ".docx"] = templates.build(d, ctx).to_bytes()
    if "cv_promoters" in doc_ids:
        pdf = cvmod.to_pdf(cvmod.render_html(ctx))
        if pdf:
            files[templates.FILENAMES["cv_promoters"] + ".pdf"] = pdf
    return files


def build_all(dossier, program, identity, profile, llm=None, today=None, progress=None, pieces=None, validated=()):
    """-> {'files': {name: bytes}, 'report': dict, 'contexte': the facts and texts of the documents, 'doc_ids'} (the last two: for revue/). Never raises for missing data: gaps become 'À compléter'.
    progress(fraction, text) is called as the work advances (the page shows a bar).
    pieces: the annex list from pieces.for_documents (label, required, provided, file): shown in the financing plan and in the report. Never blocks.
    validated: fields holding a reused text the person has validated: no model call rewrites them."""
    tick = progress or (lambda f, t: None)
    tick(0.05, "Mise en forme des textes du porteur")
    refused = {}
    formal_texts, forigin, review = formalmod.make_formal(dossier.record, llm, validated, refused)
    ctx = templates.make_context(dossier.record, program, identity, profile, today=today, formal_texts=formal_texts)
    ctx["refus"] = [(k, [controles.NOMBRE if any("nombres" in p for p in v) else controles.REDACTION]) for k, v in refused.items()]
    known = controles.permis(ctx)
    for k in [k for k, o in forigin.items() if o == "model"]:                        # the last word on every rewritten field
        codes = controles.controler(formal_texts[k], ctx, known)
        if codes:
            formal_texts[k], still_first_person = formalmod.rules(k, dossier.record[k])
            forigin[k] = "rules"
            review += [k] if still_first_person and k not in review else []
            _refuse(ctx, k, codes)
    ctx["pieces"] = list(pieces or [])
    tick(0.25, "Rédaction des sections")
    wanted = []
    for d in dossier.doc_ids:
        wanted += [x for x in DOC_SECTIONS.get(d, []) if x not in wanted]
    drafted = draft_many(wanted, ctx, llm)
    for s, (text, origin) in drafted.items():                                        # and on every section, wherever it comes from (cache included)
        codes = controles.controler(text, ctx, known) if origin == "model" else []
        if codes:
            drafted[s] = (prose.fallback(s, ctx["record"], ctx), "template")
            _refuse(ctx, s, codes)
    narr = {k: v[0] for k, v in drafted.items()}
    ctx["narr"] = narr
    origins = {d: "model" for d in dossier.doc_ids for x in DOC_SECTIONS.get(d, []) if drafted[x][1] == "model"}
    files = fichiers(ctx, dossier.doc_ids, lambda i, d: tick(0.6 + 0.35 * i / max(len(dossier.doc_ids), 1), "Mise en page : " + templates.display_name(d)))
    rep = report(dossier, ctx, origins, review)
    rep["formal_origin"] = forigin
    rep["refus"] = [{"texte": s, "motifs": codes} for s, codes in ctx["refus"]]
    name = lambda s: prose.SECTIONS[s]["title"] if s in prose.SECTIONS else F.BY_KEY[s]["label"]
    if ctx["refus"]:
        logged = controles.journaliser(ctx["refus"])
        rep["findings"].append(("warning", "Textes proposés par le modèle et refusés par les contrôles ; le texte standard les remplace : " +
                                ", ".join(dict.fromkeys(name(s) for s, _ in ctx["refus"])) + "." + ("" if logged else " Ce refus n'a pas pu être noté dans le journal d'audit.")))
    promises = [name(k) for k, t in formal_texts.items() if controles.promesse(t)]
    if controles.promesse((dossier.record.get("cv") or {}).get("profile") or ""):
        promises.append("Profil du CV")
    if promises:                                                                     # the person's own words: never rewritten, but said
        rep["findings"].append(("warning", "Une promesse de résultat ou d'obtention est écrite dans : " + ", ".join(promises) + ". Reformulez : personne ne peut la garantir."))
    files["Rapport_de_preparation.docx"] = report_docx(rep, ctx).to_bytes()
    tick(1.0, "Terminé")
    return {"files": files, "report": rep, "contexte": ctx, "doc_ids": list(dossier.doc_ids)}
