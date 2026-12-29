"""The promoter's CV: structured fields in, a designed PDF (HTML printed by Chromium) and a Word version out.

Rules: no photo, no ID number. Every line of the CV comes from what the person typed; the model may only rephrase a short
profile (3-4 lines) as a PROPOSAL to read and accept, and that text is refused if it brings a number or a name that is not
in the facts. Without a model a plain profile is composed from the same facts.

The CV lives in record["cv"] (a plain dict). record["education_experience"] is kept in step with it (to_text) so every other
document of the dossier keeps reading one source."""
import html
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import controles

EMPTY = {"profile": "", "experiences": [], "education": [], "skills": [], "languages": [], "tools": [], "achievements": []}
LEVELS = ("langue maternelle", "courant", "bon niveau", "intermédiaire", "notions", "débutant")
DIPLOMA = re.compile(r"\b(licence|master|bac|baccalaur|dipl[oô]m|doctorat|ing[ée]nieur|certificat|bts|dut|dts|technicien|formation|ofppt|cycle|mba)", re.I)


# ------------------------------------------------------------------------------------------------------------ parsing
def _clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip(" ;,-\u2022")


def parse_list(text):
    return [x for x in (_clean(p) for p in re.split(r"[\n;,]", str(text or ""))) if x]


def parse_experiences(text):
    """One experience per line: 'période | poste | organisme | mission ; mission'."""
    out = []
    for line in str(text or "").splitlines():
        parts = [_clean(p) for p in line.split("|")]
        if not any(parts):
            continue
        if len(parts) == 1:
            out.append({"period": "", "title": parts[0], "org": "", "missions": []})
            continue
        parts += [""] * (4 - len(parts))
        out.append({"period": parts[0], "title": parts[1], "org": parts[2],
                    "missions": [x for x in (_clean(m) for m in re.split(r"[;•]", " | ".join(parts[3:]).strip(" |"))) if x]})
    return [e for e in out if e["title"] or e["org"]]


def parse_education(text):
    """One diploma per line: 'année | diplôme | établissement'."""
    out = []
    for line in str(text or "").splitlines():
        parts = [_clean(p) for p in line.split("|")]
        if not any(parts):
            continue
        if len(parts) == 1:
            m = re.search(r"\b(19|20)\d{2}\b", parts[0])
            out.append({"year": m.group(0) if m else "", "degree": _clean(re.sub(r"\(?\b(19|20)\d{2}\b\)?", "", parts[0])), "school": ""})
        else:
            parts += [""] * (3 - len(parts))
            out.append({"year": parts[0], "degree": parts[1], "school": parts[2]})
    return [e for e in out if e["degree"]]


def parse_languages(text):
    out = []
    for p in re.split(r"[\n;,]", str(text or "")):
        p = _clean(p)
        if not p:
            continue
        bits = re.split(r"\s*[:–]\s*|\s+-\s+", p, maxsplit=1)
        out.append({"name": _clean(bits[0]).capitalize(), "level": _clean(bits[1]) if len(bits) > 1 else ""})
    return out


def format_experiences(items):
    return "\n".join(" | ".join([e.get("period", ""), e.get("title", ""), e.get("org", ""), " ; ".join(e.get("missions") or [])]).rstrip(" |") for e in items)


def format_education(items):
    return "\n".join(" | ".join([e.get("year", ""), e.get("degree", ""), e.get("school", "")]).rstrip(" |") for e in items)


def format_languages(items):
    return "\n".join(f"{x['name']} : {x['level']}" if x.get("level") else x["name"] for x in items)


def normalize(cv):
    cv = dict(cv or {})
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in EMPTY.items()}
    out["profile"] = _clean(cv.get("profile"))
    for k in ("experiences", "education", "languages"):
        out[k] = [dict(x) for x in (cv.get(k) or []) if isinstance(x, dict)]
    for k in ("skills", "tools", "achievements"):
        out[k] = [_clean(x) for x in (cv.get(k) or []) if _clean(x)]
    return out


def is_empty(cv):
    cv = normalize(cv)
    return not (cv["experiences"] or cv["education"])


def from_text(text):
    """Best effort: split the old free 'formation et expérience' text into a diploma list and an experience list."""
    exp, edu = [], []
    for item in [x for x in (_clean(p) for p in re.split(r"[;\n]", str(text or ""))) if x]:
        if DIPLOMA.search(item):
            edu += parse_education(item)
        else:
            m = re.match(r"(\d+\s*(?:ans?|mois))\s+(?:de |d')?(.*)", item, re.I)
            exp.append({"period": m.group(1) if m else "", "title": _clean(m.group(2) if m else item), "org": "", "missions": []})
    return normalize({"experiences": exp, "education": edu})


def to_text(cv):
    """One line per item for record['education_experience'] (read by the other documents)."""
    cv = normalize(cv)
    parts = []
    for e in cv["education"]:
        parts.append(", ".join(x for x in (e["degree"], e.get("school", "")) if x) + (f" ({e['year']})" if e.get("year") else ""))
    for e in cv["experiences"]:
        s = ", ".join(x for x in (e["title"], e.get("org", "")) if x)
        parts.append(s + (f" ({e['period']})" if e.get("period") else ""))
    return " ; ".join(parts)


def hints(cv):
    """What would make the CV more convincing. Never blocks anything."""
    cv = normalize(cv)
    out = []
    if not cv["experiences"]:
        out.append("aucune expérience professionnelle renseignée")
    elif not any(e.get("missions") for e in cv["experiences"]):
        out.append("ajoutez les missions principales de chaque expérience")
    if not cv["education"]:
        out.append("aucune formation renseignée")
    if len(cv["skills"]) < 3:
        out.append("au moins trois compétences clés")
    if not cv["languages"]:
        out.append("les langues parlées")
    if not cv["achievements"]:
        out.append("une ou deux réalisations concrètes")
    return out


# ------------------------------------------------------------------------------------------------------------ profile
def plain_profile(record, cv):
    """A profile composed from the facts only (no model)."""
    cv = normalize(cv)
    rec = record or {}
    bits = []
    if cv["experiences"]:
        e = cv["experiences"][0]
        who = " ".join(x for x in (e["title"], f"chez {e['org']}" if e.get("org") else "") if x)
        bits.append((who[:1].upper() + who[1:] + ".") if who else "")
    if rec.get("project_title"):
        bits.append(f"Porte le projet « {rec['project_title']} »" + (f" à {rec['city']}" if rec.get("city") else "") + ".")
    if cv["education"]:
        bits.append("Formation : " + cv["education"][0]["degree"] + ".")
    if cv["skills"][:3]:
        bits.append("Points forts : " + ", ".join(cv["skills"][:3]) + ".")
    return " ".join(b for b in bits if b)


def _numbers(text):
    return set(re.findall(r"\d+", str(text or "")))


def propose_profile(record, cv, llm):
    """-> (text, origin). The model only rephrases the facts; refused text falls back to the plain profile."""
    base = plain_profile(record, cv)
    if not llm or not getattr(llm, "available", False) or not base:
        return base, "template"
    facts = {"experiences": normalize(cv)["experiences"], "formation": normalize(cv)["education"], "competences": normalize(cv)["skills"],
             "projet": (record or {}).get("project_title", "")}
    import json
    got = llm.extract("Faits : " + json.dumps(facts, ensure_ascii=False) + "\nÉcris en français, à la troisième personne, un profil professionnel de trois à quatre phrases courtes "
                      "pour un CV. N'utilise que ces faits : aucun chiffre, nom propre, employeur ni diplôme absent des faits, aucune promesse. Réponds en JSON {\"profile\": texte}.",
                      system="Tu rédiges le résumé d'un CV. Le candidat relira et corrigera.")
    t = (got or {}).get("profile") if isinstance(got, dict) else None
    known = _numbers(json.dumps(facts, ensure_ascii=False))
    if not isinstance(t, str) or not 120 <= len(t.strip()) <= 600 or _numbers(t) - known or re.search(r"https?://|www\.|@|\[|\*\*", t) \
            or controles.promesse(t) or controles.personnels(t, facts):
        return base, "template"
    return _clean(t), "model"


# ------------------------------------------------------------------------------------------------------------ header data
def person(ctx):
    idt, rec = ctx["identity"], ctx["record"]
    from . import templates as T
    return {"name": ctx["promoter_name"], "birth": T.birth_fr(idt.get("birth_date")) if idt.get("birth_date") else "",
            "address": (idt.get("address") or "").title(), "phone": str(rec.get("phone") or ""), "email": str(rec.get("email") or ""),
            "role": (rec.get("project_title") or "").strip(), "company": (rec.get("company_name") or "").strip()}


def get(ctx):
    """The CV to print: the structured one, or one read from the free text."""
    rec = ctx["record"]
    cv = normalize(rec.get("cv"))
    if is_empty(cv) and rec.get("education_experience"):
        old = from_text(rec["education_experience"])
        cv["experiences"], cv["education"] = old["experiences"], old["education"]
    if not cv["profile"]:
        cv["profile"] = plain_profile(rec, cv)
    return cv


# ------------------------------------------------------------------------------------------------------------ HTML / PDF
_FONTS = Path(__file__).resolve().parent.parent / "static" / "fonts"
_E = html.escape


def render_html(ctx, cv=None):
    cv = normalize(cv) if cv is not None else get(ctx)
    p = person(ctx)

    def li(items):
        return "".join(f"<li>{_E(x)}</li>" for x in items)

    def face(fam, file, w, style="normal"):
        f = _FONTS / file
        return f"@font-face{{font-family:'{fam}';src:url('{f.as_uri()}') format('woff2');font-weight:{w};font-style:{style}}}" if f.exists() else ""
    side = []
    contact = [x for x in (("Né(e) le " + p["birth"]) if p["birth"] else "", p["address"], p["phone"], p["email"]) if x]
    if contact:
        side.append("<h3>Contact</h3><ul class='plain'>" + li(contact) + "</ul>")
    if cv["skills"]:
        side.append("<h3>Compétences</h3><ul class='dots'>" + li(cv["skills"]) + "</ul>")
    if cv["tools"]:
        side.append("<h3>Outils</h3><p class='chips'>" + "".join(f"<span>{_E(x)}</span>" for x in cv["tools"]) + "</p>")
    if cv["languages"]:
        side.append("<h3>Langues</h3>" + "".join(f"<div class='lang'><b>{_E(x['name'])}</b><i>{_E(x.get('level', ''))}</i></div>" for x in cv["languages"]))
    main = []
    if cv["profile"]:
        main.append(f"<section><h2>Profil</h2><p>{_E(cv['profile'])}</p></section>")
    if cv["experiences"]:
        rows = ""
        for e in cv["experiences"]:
            org = f"<span class='org'>{_E(e['org'])}</span>" if e.get("org") else ""
            ms = f"<ul>{li(e['missions'])}</ul>" if e.get("missions") else ""
            rows += f"<article><div class='when'>{_E(e.get('period', ''))}</div><div><h4>{_E(e['title'])}{org}</h4>{ms}</div></article>"
        main.append(f"<section><h2>Expérience professionnelle</h2>{rows}</section>")
    if cv["education"]:
        rows = "".join(f"<article><div class='when'>{_E(e.get('year', ''))}</div><div><h4>{_E(e['degree'])}" +
                       (f"<span class='org'>{_E(e['school'])}</span>" if e.get("school") else "") + "</h4></div></article>" for e in cv["education"])
        main.append(f"<section><h2>Formation</h2>{rows}</section>")
    if cv["achievements"]:
        main.append(f"<section><h2>Réalisations</h2><ul class='dots'>{li(cv['achievements'])}</ul></section>")
    if p["role"]:
        main.append(f"<section><h2>Projet porté</h2><p><b>{_E(p['role'])}</b>" + (f" - {_E(p['company'])}" if p["company"] else "") + "</p></section>")
    css = (face("Cormorant Garamond", "cormorant-garamond-latin-600-normal.woff2", 600) + face("Hanken Grotesk", "hanken-grotesk-latin-400-normal.woff2", 400) +
           face("Hanken Grotesk", "hanken-grotesk-latin-600-normal.woff2", 600) + """
@page{size:A4;margin:12mm 0 12mm 0}
*{box-sizing:border-box}html{background:linear-gradient(to right,#2B2A27 68mm,#fff 68mm)}
body{margin:0;padding:0 14mm 0 82mm;font:9.6pt/1.45 'Hanken Grotesk','Segoe UI',Arial,sans-serif;color:#2B2A27}
aside{position:absolute;top:0;left:0;width:68mm;padding:0 8mm 0 9mm;color:#EDEAE3}
aside h3{font:600 8pt 'Hanken Grotesk',Arial,sans-serif;letter-spacing:.16em;text-transform:uppercase;color:#D1B26F;margin:18pt 0 6pt;border-bottom:.5pt solid #5b5750;padding-bottom:3pt}
aside ul{margin:0;padding:0;list-style:none}aside li{margin:0 0 4pt;font-size:8.8pt;overflow-wrap:anywhere}
.dots li:before{content:'';display:inline-block;width:4pt;height:4pt;border-radius:50%;background:#D1B26F;margin-right:6pt;vertical-align:middle}
.chips span{display:inline-block;border:.5pt solid #8a8478;border-radius:9pt;padding:1.5pt 7pt;margin:0 3pt 4pt 0;font-size:8.2pt}
.lang{display:flex;justify-content:space-between;font-size:8.8pt;margin-bottom:4pt}.lang i{color:#B8B3A8;font-style:normal}
header{margin:0 0 6pt}header h1{font:600 30pt/1.05 'Cormorant Garamond',Georgia,serif;margin:0;letter-spacing:.01em}
header p{margin:5pt 0 0;color:#8C6A2B;font-weight:600;letter-spacing:.06em;text-transform:uppercase;font-size:8.6pt}
h2{font:600 8.6pt 'Hanken Grotesk',Arial,sans-serif;letter-spacing:.16em;text-transform:uppercase;color:#8C6A2B;margin:16pt 0 7pt;display:flex;align-items:center;gap:8pt}
h2:after{content:'';flex:1;border-top:.5pt solid #d8d3c8}
section p{margin:0}article{display:grid;grid-template-columns:24mm 1fr;gap:4mm;margin-bottom:8pt;break-inside:avoid}
.when{font-size:8.4pt;color:#6B675E;padding-top:1.5pt}h4{margin:0;font-size:10pt;font-weight:600}.org{display:block;font-weight:400;color:#6B675E;font-size:9pt}
article ul,section>ul{margin:3pt 0 0;padding-left:11pt}article li,section>ul li{margin-bottom:2pt}
section>ul.dots{list-style:none;padding:0}section>ul.dots li:before{background:#8C6A2B}
""")
    return (f"<!doctype html><html lang='fr'><head><meta charset='utf-8'><title>CV - {_E(p['name'])}</title><style>{css}</style></head><body>"
            f"<aside>{''.join(side)}</aside><header><h1>{_E(p['name'])}</h1>" + (f"<p>{_E(p['role'])}</p>" if p["role"] else "") + f"</header>{''.join(main)}</body></html>")


def to_pdf(html_text):
    """HTML -> PDF bytes with Chromium (Playwright), or None when no browser is available. Never raises.
    FUNDPILOT_CV_PDF=0 turns it off (the page tests do: starting a browser per build makes them slow)."""
    if os.environ.get("FUNDPILOT_CV_PDF") == "0":
        return None
    def run():
        import tempfile
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "cv.html"
            f.write_text(html_text, encoding="utf-8")
            with sync_playwright() as pw:
                exe = os.environ.get("FUNDPILOT_CHROME")
                b = pw.chromium.launch(**({"executable_path": exe} if exe else {}))
                try:
                    pg = b.new_page()
                    pg.goto(f.as_uri())
                    pg.evaluate("document.fonts.ready")
                    return pg.pdf(prefer_css_page_size=True, print_background=True)
                finally:
                    b.close()
    try:
        with ThreadPoolExecutor(1) as ex:
            return ex.submit(run).result(timeout=60)
    except Exception:
        return None


# ------------------------------------------------------------------------------------------------------------ Word
def to_docx(ctx, cv=None):
    from .docx_writer import Docx
    cv = normalize(cv) if cv is not None else get(ctx)
    p = person(ctx)
    d = Docx("Curriculum vitae", header_text=f"Curriculum vitae - {p['name']}")
    d.title(p["name"], p["role"] or None)
    d.p("  |  ".join(x for x in (p["address"], p["phone"], p["email"]) if x), color="6B675E", size=19)
    if p["birth"]:
        d.p("Né(e) le " + p["birth"], color="6B675E", size=19)
    if cv["profile"]:
        d.h("Profil")
        d.p(cv["profile"])
    if cv["experiences"]:
        d.h("Expérience professionnelle")
        for e in cv["experiences"]:
            d.p("**" + e["title"] + "**" + (f" - {e['org']}" if e.get("org") else "") + (f"  ({e['period']})" if e.get("period") else ""), after=40, keep_next=True)
            if e.get("missions"):
                d.bullets(e["missions"])
    if cv["education"]:
        d.h("Formation")
        d.bullets([f"**{e['degree']}**" + (f", {e['school']}" if e.get("school") else "") + (f" ({e['year']})" if e.get("year") else "") for e in cv["education"]])
    rows = [(k, v) for k, v in (("Compétences", ", ".join(cv["skills"])), ("Outils", ", ".join(cv["tools"])),
                                ("Langues", ", ".join(f"{x['name']} ({x['level']})" if x.get("level") else x["name"] for x in cv["languages"]))) if v]
    if rows:
        d.h("Compétences, outils et langues")
        d.kv_table(rows)
    if cv["achievements"]:
        d.h("Réalisations")
        d.bullets(cv["achievements"])
    if p["role"]:
        d.h("Projet porté")
        d.p(f"**{p['role']}**" + (f" - {p['company']}" if p["company"] else ""))
    return d
