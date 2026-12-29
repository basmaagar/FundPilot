"""Turning what the user typed into formal French sentences for the documents.

Two layers, same output shape (one or two complete sentences per field):
 - `rules`: deterministic clean-up and framing (always available). It fixes case and punctuation, turns first-person wording
   into third person for a known list of verbs, and frames the text in a sentence ("Le projet répond au constat suivant : ...").
   It cannot truly rewrite a long free-form sentence; anything still written in the first person is reported for review.
 - `model`: when a model is available it rewrites each field. The rewrite is kept only if it passes `check` (no new numbers,
   no lost numbers, no invented names, French, third person, sensible length); otherwise the rules text is used."""
import json
import re
import unicodedata

from . import fields as F

FORMAL_KEYS = ["project_summary", "need_problem", "offer", "target_customers", "competitors", "competitive_advantage", "sales_channels",
               "marketing_plan", "market_notes", "premises", "risks", "team_description", "company_history", "education_experience", "traction", "esg_practices"]
KEEP_AS_TITLE = ["project_title"]

INSTR = {
    "project_summary": "une phrase qui présente en quoi consiste le projet",
    "need_problem": "une phrase qui décrit le besoin ou le problème auquel répond le projet",
    "offer": "une phrase qui présente les produits ou services proposés",
    "target_customers": "une phrase qui décrit la clientèle visée",
    "competitors": "une ou deux phrases qui décrivent la concurrence",
    "competitive_advantage": "une phrase qui décrit l'avantage concurrentiel",
    "sales_channels": "une phrase qui décrit les canaux de vente",
    "marketing_plan": "une phrase qui décrit les actions marketing",
    "market_notes": "une phrase qui rapporte ce que le porteur a observé sur le marché",
    "premises": "une phrase qui décrit le local ou le lieu d'activité",
    "risks": "une ou deux phrases qui présentent les risques et les mesures prévues",
    "team_description": "une phrase qui décrit l'équipe",
    "company_history": "une ou deux phrases qui présentent l'historique de l'entreprise",
    "education_experience": "une ou deux phrases qui présentent la formation et l'expérience du porteur de projet",
    "traction": "une ou deux phrases qui présentent les preuves de traction (prototype, clients, utilisateurs)",
    "esg_practices": "une ou deux phrases qui présentent les pratiques environnementales, sociales et de gouvernance",
}

# --------------------------------------------------------------------------------------------------- rules
SUBJECT = "le porteur de projet"
ORG = "l'entreprise"
I_VERBS = {"veux": "souhaite", "souhaite": "souhaite", "vais": "va", "compte": "compte", "prévois": "prévoit", "suis": "est", "ai": "a", "fais": "fait",
           "vends": "vend", "propose": "propose", "fabrique": "fabrique", "produis": "produit", "vise": "vise", "utilise": "utilise", "travaille": "travaille",
           "dispose": "dispose", "offre": "offre", "distribue": "distribue", "cherche": "cherche", "dois": "doit", "peux": "peut", "possède": "possède",
           "commercialise": "commercialise", "développe": "développe", "gère": "gère", "ouvre": "ouvre", "lance": "lance"}
WE_VERBS = {"voulons": "veut", "souhaitons": "souhaite", "allons": "va", "sommes": "est", "avons": "a", "vendons": "vend", "proposons": "propose",
            "fabriquons": "fabrique", "produisons": "produit", "visons": "vise", "comptons": "compte", "prévoyons": "prévoit", "utilisons": "utilise",
            "travaillons": "travaille", "disposons": "dispose", "offrons": "offre", "distribuons": "distribue", "cherchons": "cherche", "devons": "doit",
            "pouvons": "peut", "possédons": "possède", "commercialisons": "commercialise", "développons": "développe", "gérons": "gère", "ouvrons": "ouvre",
            "lançons": "lance", "faisons": "fait", "ciblons": "cible", "livrons": "livre", "importons": "importe", "exportons": "exporte"}
REFLEXIVE = {"distinguons": "se distingue", "positionnons": "se positionne", "appuyons": "s'appuie", "engageons": "s'engage", "concentrons": "se concentre",
             "spécialisons": "se spécialise", "différencions": "se différencie", "adressons": "s'adresse", "développons": "se développe", "installons": "s'installe"}
FEMININE = {"société", "entreprise", "activité", "boutique", "clientèle", "production", "équipe", "marque", "offre", "gamme", "force", "stratégie",
            "approche", "usine", "ferme", "coopérative", "cuisine", "plateforme", "page", "présence", "expérience", "formation", "structure", "vente", "idée"}
NOUN_START = {"création": "la création", "ouverture": "l'ouverture", "développement": "le développement", "lancement": "le lancement",
              "extension": "l'extension", "acquisition": "l'acquisition", "modernisation": "la modernisation", "achat": "l'achat",
              "installation": "l'installation", "mise en place": "la mise en place", "construction": "la construction", "production": "la production"}
FIRST_PERSON = re.compile(r"\b(je|j'|j’|nous|notre|nos|mon|ma|mes|moi|me|m')\b", re.I)
ABBREV = {r"\bsvp\b": "", r"\bpr\b": "pour", r"\bqd\b": "quand", r"\bds\b": "dans", r"\bavc\b": "avec", r"\bbcp\b": "beaucoup", r"\bqq\b": "quelques",
          r"\bex\b\.?": "par exemple", r"\bpq\b": "pourquoi", r"\betc\b\.?": "etc."}


def _vowel(w):
    return unicodedata.normalize("NFKD", w[:1].lower())[:1] in "aeiouyh"


def clean(text):
    t = re.sub(r"\s+", " ", str(text or "").replace(" ", " ").replace(" ", " ")).strip()
    t = t.replace("’", "'")
    t = re.sub(r"\s+([,;:.!?])", r"\1", t)
    t = re.sub(r"([,;:])(?=\S)", r"\1 ", t)
    t = re.sub(r"[.;,\s]+$", "", t)
    for pat, rep in ABBREV.items():
        t = re.sub(pat, rep, t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()


def cap(t):
    return t[:1].upper() + t[1:] if t else t


def lc(t):
    """Lower-case the first letter unless the first word is an acronym or starts with a digit."""
    if not t or t[0].isdigit() or (len(t) > 1 and t[1].isupper()):
        return t
    return t[:1].lower() + t[1:]


def third_person(t):
    """je/nous + a known verb -> le porteur de projet / l'entreprise; mon/ma/notre... -> son/sa/ses. Unknown forms are left as typed."""
    def verb(subject, table):
        def f(m):
            v = m.group(2).lower()
            return f"{subject} {table[v]}" if v in table else m.group(0)
        return f
    t = re.sub(r"\b(je|j')\s*(" + "|".join(I_VERBS) + r")\b", verb(SUBJECT, I_VERBS), t, flags=re.I)
    t = re.sub(r"\b(j')\s*(ai)\b", f"{SUBJECT} a", t, flags=re.I)
    t = re.sub(r"\b(nous)\s+(" + "|".join(WE_VERBS) + r")\b", verb(ORG, WE_VERBS), t, flags=re.I)
    t = re.sub(r"\bnous nous (" + "|".join(REFLEXIVE) + r")\b", lambda m: f"{ORG} " + REFLEXIVE[m.group(1).lower()], t, flags=re.I)

    def poss(m):
        w, nxt = m.group(1).lower(), m.group(2)
        if w in ("mes", "nos"):
            return "ses " + nxt
        fem = w == "ma" or (w == "notre" and nxt.lower() in FEMININE)
        if fem:
            return ("son " if _vowel(nxt) else "sa ") + nxt
        return "son " + nxt
    t = re.sub(r"\b(mon|ma|mes|notre|nos)\s+(\w+)", poss, t, flags=re.I)
    return t


def needs_review(text):
    """True when first-person wording is still there after the rules."""
    return bool(FIRST_PERSON.search(text or ""))


def _split_parts(t):
    return [p.strip() for p in re.split(r"[;\n]+", t) if p.strip()]


def frame(key, t):
    """t: cleaned, third-person text without final punctuation. -> a complete sentence."""
    if key == "project_summary":
        first = t.split(" ")[0].lower() if t else ""
        for k in sorted(NOUN_START, key=len, reverse=True):
            if t.lower().startswith(k):
                return f"Le projet consiste en {NOUN_START[k]}{t[len(k):]}."
        return cap(t) + "."
    frames = {"need_problem": "Le projet répond au constat suivant : {}.", "offer": "L'offre comprend : {}.", "target_customers": "Le projet s'adresse à : {}.",
              "competitors": "Concurrence identifiée : {}.", "competitive_advantage": "Avantage concurrentiel : {}.", "sales_channels": "Les ventes s'effectueront par : {}.",
              "marketing_plan": "Le plan d'action marketing comprend : {}.", "market_notes": "Éléments de marché relevés par le porteur de projet : {}.",
              "premises": "Lieu d'activité : {}.", "risks": "Risques identifiés et mesures de maîtrise : {}.",
              "team_description": "L'équipe est composée de : {}.", "company_history": "Historique de l'entreprise : {}.",
              "education_experience": "Parcours du porteur de projet : {}.", "traction": "Preuves de traction : {}.",
              "esg_practices": "Pratiques environnementales, sociales et de gouvernance : {}."}
    if key == "team_description" and t.lower() in ("seul", "seule", "moi seul", "moi seule", "moi-même"):
        return "Le projet est porté par une seule personne."
    return frames[key].format(lc(t)) if key in frames else cap(t) + "."


def rules(key, text):
    """Deterministic formal version of one field. -> (sentence(s), needs_review)."""
    t = clean(text)
    if not t:
        return "", False
    if key in KEEP_AS_TITLE:
        return cap(t), False
    t = third_person(t)
    review = needs_review(t)
    if key not in FORMAL_KEYS:
        return cap(t), review
    return frame(key, t), review


# --------------------------------------------------------------------------------------------------- checker for model rewrites
def _nums(text):
    out = []
    for m in re.finditer(r"\d[\d\s .,]*\d|\d", text or ""):
        n = F.to_number(m.group(0))
        if n is not None:
            out.append(round(n, 2))
    return sorted(out)


def _words(t):
    s = unicodedata.normalize("NFKD", t.lower())
    return set(re.findall(r"[a-z0-9]+", "".join(c for c in s if not unicodedata.combining(c))))


FR = {"le", "la", "les", "de", "des", "du", "et", "un", "une", "pour", "par", "dans", "en", "au", "aux", "sur", "est", "sont", "avec", "qui", "que", "à", "d'", "l'"}
EN = {"the", "and", "of", "with", "is", "are", "for", "this", "that", "will", "our"}


def check(raw, out):
    """Problems with a rewritten field (empty list = accepted)."""
    p = []
    if _nums(raw) != _nums(out):
        p.append("les nombres doivent rester exactement ceux du texte d'origine")
    if re.search(r"https?://|www\.|@|\*\*|\[|\]", out):
        p.append("lien, adresse ou balisage interdit")
    if FIRST_PERSON.search(out):
        p.append("le texte doit être à la troisième personne (le porteur de projet, l'entreprise)")
    rw, ow = len(raw.split()), len(out.split())
    if ow < max(3, rw * 0.5) or ow > max(40, rw * 3.5):
        p.append("longueur inadaptée")
    toks = re.findall(r"[\wÀ-ÿ'-]+", out.lower())
    if toks and (sum(t in FR for t in toks) / len(toks) < 0.06 or sum(t in EN for t in toks) / len(toks) > 0.02):
        p.append("le texte doit être en français")
    known = _words(raw) | _words("projet porteur entreprise ")
    invented = []
    for m in re.finditer(r"(?<![.!?]\s)(?<!^)\b([A-ZÀ-Ý][\wÀ-ÿ-]{2,})", out):
        if _words(m.group(1)) - known and m.start() > 0 and not re.search(r"[.!?:]\s*$", out[:m.start()]):
            invented.append(m.group(1))
    if invented:
        p.append("noms propres absents du texte d'origine : " + ", ".join(sorted(set(invented))[:4]))
    return p


def model_rewrite(items, llm, tries=2, refused=None):
    """items: {key: raw}. One JSON call for all fields; each field is checked separately; failed ones get one retry. -> {key: text}.
    refused: a dict that receives {key: problems} for the rewrites that were not kept."""
    if llm is None or not getattr(llm, "available", False) or not items:
        return {}
    accepted, pending, feedback = {}, dict(items), {}
    for _ in range(tries):
        if not pending:
            break
        spec = "\n".join(f"- {k} : {INSTR[k]}" + (f" (corrige : {'; '.join(feedback[k])})" if k in feedback else "") for k in pending)
        out = llm.extract("Réécris chaque texte ci-dessous en français formel et professionnel, pour un dossier de financement bancaire. "
                          "Règles strictes : troisième personne (« le porteur de projet », « l'entreprise », « le projet »), une ou deux phrases complètes ; "
                          "conserve tous les chiffres et tous les noms propres EXACTEMENT ; n'ajoute aucun fait, chiffre, nom, client, date ou promesse ; "
                          "ne supprime aucune information ; pas de liste ni de balisage. Réponds en JSON {clé: texte}.\nCONSIGNES PAR CLÉ:\n" + spec +
                          "\n\nTEXTES:\n" + json.dumps(pending, ensure_ascii=False),
                          system="Tu es un rédacteur de dossiers de financement. Tu reformules sans rien inventer.")
        if not isinstance(out, dict):
            break
        for k in list(pending):
            v = out.get(k)
            if isinstance(v, str) and v.strip():
                probs = check(pending[k], v.strip())
                if not probs:
                    accepted[k] = v.strip()
                    pending.pop(k)
                    feedback.pop(k, None)
                else:
                    feedback[k] = probs
    if refused is not None:
        refused.update(feedback)
    return accepted


def make_formal(record, llm=None, validated=(), refused=None):
    """-> (formal {key: sentence(s)}, origin {key: 'model'|'rules'}, review [keys still in first person]).
    validated: keys whose text the person has already validated; they are never sent to the model."""
    formal, origin, review = {}, {}, []
    raw = {k: record[k] for k in KEEP_AS_TITLE + FORMAL_KEYS if F.has(record, k) and isinstance(record[k], str)}
    for k, v in raw.items():
        formal[k], rv = rules(k, v)
        origin[k] = "rules"
        if rv:
            review.append(k)
    todo = {k: clean(v) for k, v in raw.items() if k in FORMAL_KEYS and k not in validated and not (k == "team_description" and clean(v).lower() in ("seul", "seule"))}
    for k, text in model_rewrite(todo, llm, refused=refused).items():
        formal[k], origin[k] = cap(text.rstrip(".")) + ".", "model"
        if k in review:
            review.remove(k)
    return formal, origin, review