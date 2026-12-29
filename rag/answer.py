"""Query rewriting (memory) and grounded answers.
Memory: the previous turns and the user's profile are used to turn a follow-up into a standalone search query.
Answers: Gemini may only use the retrieved passages and the rule-checker results; every statement must carry a
source tag, tags are validated, numbers are checked against the sources, and otherwise we fall back to the
plain passages. If no key is set or the API fails, everything still works without the LLM."""
import json, re, unicodedata
from . import gemini
from .bm25 import norm

ALIASES = {
    "intelaka": ["intelaka", "intelak", "intilaka"], "damane_express": ["damane express"], "ilayki_invest": ["ilayki"],
    "indh_entrepreneurship": ["indh"], "tech_start": ["tech start"], "charte_tpme": ["charte", "charter", "tpme", "prime d'investissement", "investment premium"],
    "tech_boost": ["tech boost"], "mdm_invest": ["mdm"], "pact_maroc_pme": ["pact", "maroc pme"], "tahfiz_anapec": ["tahfiz", "anapec"],
    "capaccess": ["capaccess", "cap access"], "start_tpe": ["start-tpe", "start tpe", "starttpe"], "green_invest": ["green invest"],
    "istitmar_tpe": ["istitmar"], "istitmar_pme": ["istitmar"],
}
FOLLOW = ("and ", "et ", "also ", "aussi ", "what about", "how about", "et pour", "et si", "same ", "meme", "pareil", "which one", "lequel", "why", "pourquoi", "that ", "this ", "it ", "celui", "ca ", "cela")
ELIG_WORDS = ("eligib", "eligible", "qualif", "am i", "can i", "do i", "puis-je", "puis je", "suis-je", "ai-je", "ai je", "mon profil", "my profile", "for me", "pour moi")


def mentioned_programs(text):
    t = norm(text)
    return [pid for pid, names in ALIASES.items() if any(n in t for n in names)]


def is_followup(question, prior):
    if not prior: return False
    t = norm(question).strip()
    return len(t.split()) <= 7 or t.startswith(FOLLOW)


def profile_summary(profile):
    return ", ".join(f"{k}={v}" for k, v in profile.items()) if profile else "(none given)"


def rewrite_query(question, history, profile, kb, key=None, use_llm=True):
    """-> {query, search_query, program_ids, language, used_llm, note}"""
    known = {p["id"]: p["name"] for p in kb["programs"]}
    prior = history[-1] if history else None
    heur_ids = mentioned_programs(question)
    follow = is_followup(question, prior)
    if not heur_ids and follow:
        heur_ids = list(prior.get("program_ids", []))
    base = {"query": question, "search_query": (prior["query"] + " " + question) if follow and prior else question,
            "program_ids": heur_ids, "language": None, "used_llm": False, "note": "rule-based rewrite"}
    if not (use_llm and gemini.api_key(key)):
        return base
    turns = "\n".join(f"User: {h['question']}\nAssistant: {h['answer'][:300]}" for h in history[-4:]) or "(no previous turns)"
    prompt = (f"Programs (id: name):\n" + "\n".join(f"- {i}: {n}" for i, n in known.items())
              + f"\n\nUser funding profile: {profile_summary(profile)}\n\nConversation so far:\n{turns}\n\nNew user message: {question}\n\n"
              'Return JSON: {"query": standalone version of the new message in the user\'s language (resolve pronouns, ellipsis and "for me" using the conversation and profile; do not invent facts), '
              '"keywords": 5 to 10 English search keywords for the question, "program_ids": ids of the programs the question is about (empty list if general or all), '
              '"language": "fr" | "en" | "ar" | "other"}')
    try:
        raw = gemini.generate(prompt, system="You rewrite follow-up questions about Moroccan funding programs into standalone search queries. Output JSON only.",
                              model=gemini.FAST_MODEL, json_mode=True, key=key, max_tokens=512)
        d = json.loads(raw)
        q = str(d["query"]).strip()
        if not q: raise ValueError("empty query")
        ids = [i for i in d.get("program_ids", []) if i in known]
        kw = str(d.get("keywords", "")).strip()
        return {"query": q, "search_query": f"{q} {kw}".strip(), "program_ids": ids or heur_ids, "language": d.get("language"),
                "used_llm": True, "note": "Gemini rewrite"}
    except Exception as e:
        base["note"] = f"rule-based rewrite (Gemini rewrite failed: {e})"
        return base


def eligibility_facts(results, program_ids=None):
    """Compact, authoritative lines from the rule checker for the programs in play."""
    lines = []
    for r in results:
        if program_ids and r["program_id"] not in program_ids: continue
        s = f'{r["name"]}: {r["verdict"]}'
        if r["unmet"]: s += "; not met: " + " | ".join(x["text"] for x in r["unmet"])
        if r["unknown"]: s += "; still to confirm: " + ", ".join(sorted({n for x in r["unknown"] for n in x.get("needs", [])}))
        if r["benefits"]: s += "; applies: " + " | ".join(r["benefits"])
        lines.append(s)
    return "\n".join(lines)


def _body(text): return text.split("\n", 1)[1] if "\n" in text else text


def build_context(hits, max_chars=1400):
    tags, blocks = {}, []
    for n, h in enumerate(hits, 1):
        tag = f"S{n}"; tags[tag] = h
        src = "; ".join(f'{s["title"]} ({s["date"]}, {s.get("reliability", "?")})' for s in h["sources"])
        blocks.append(f'[{tag}] chunk={h["chunk_id"]} verification={h.get("verification")} sources: {src}\n{_body(h["text"])[:max_chars]}')
    return tags, "\n\n".join(blocks)


SYSTEM = ("You are FundPilot's funding assistant for Moroccan entrepreneurs. Answer ONLY from the SOURCES and the ELIGIBILITY RESULTS provided.\n"
          "1. End every factual statement with its source tag, e.g. [S2]; facts taken from the eligibility results use [E].\n"
          "2. If the sources do not contain the answer, say so plainly and say what to check. Never invent amounts, rates, dates, phone numbers, emails or document lists.\n"
          "3. If a source has verification 'unconfirmed_on_operator_page' or passages conflict, say so in one sentence.\n"
          "4. For eligibility questions rely on the ELIGIBILITY RESULTS (authoritative) and say which information is missing.\n"
          "5. Reply in the language of the user's question, in at most about 150 words; short bullets are fine.\n"
          "6. This is guidance, not an official decision.\n"
          'Return JSON only: {"answer": "text with [S#] tags", "used": ["S1", "E"]}')

_TAG = re.compile(r"\[(S\d+|E)\]")
_NUM = re.compile(r"\d[\d\s., ]*\d|\d")


def numbers(text):
    """Numbers as digit strings with separators removed (so 200,000 = 200 000 = 200.000); single digits ignored."""
    t = _TAG.sub(" ", text)
    return {re.sub(r"[\s., ]", "", m) for m in _NUM.findall(t)} - {m for m in "0123456789"}


def ungrounded_numbers(answer, *source_texts):
    allowed = set()
    for s in source_texts: allowed |= numbers(s)
    return sorted(numbers(answer) - allowed)


def extractive(hits, n=3):
    out = []
    for h in hits[:n]:
        out.append(f'**{h["program_id"]} · {h["section"]}**\n{_body(h["text"])}')
    return "\n\n".join(out) if out else "No passage found for this question."


def answer_question(question, rewritten, hits, facts, key=None, use_llm=True, model=None):
    """-> {mode, answer, used (chunk ids), tags {tag: chunk_id}, warnings}"""
    tags, ctx = build_context(hits)
    res = {"mode": "extractive", "answer": extractive(hits), "used": [h["chunk_id"] for h in hits[:3]],
           "tags": {t: h["chunk_id"] for t, h in tags.items()}, "warnings": []}
    if not hits:
        return res
    if not (use_llm and gemini.api_key(key)):
        res["warnings"].append("No Gemini key: showing the matching passages.")
        return res
    prompt = f"SOURCES:\n{ctx}\n\nELIGIBILITY RESULTS [E]:\n{facts or '(no profile given or no program in play)'}\n\nUSER QUESTION: {question}\n(standalone form: {rewritten['query']})"
    try:
        raw = gemini.generate(prompt, system=SYSTEM, model=model or gemini.MODEL, json_mode=True, key=key, max_tokens=2048)
        try:
            d = json.loads(raw); text = str(d["answer"]).strip()
        except Exception:
            text = raw.strip()  # model ignored JSON mode: validate the text itself
        found = set(_TAG.findall(text))
        valid = set(tags) | ({"E"} if facts else set())
        bad = found - valid
        if bad:
            for b in bad: text = text.replace(f"[{b}]", "")
            res["warnings"].append("Removed citation tags that do not exist: " + ", ".join(sorted(bad)))
        found &= valid
        refusal = not found and any(w in text.lower() for w in ("not contain", "no information", "pas d'information", "ne contiennent pas", "ne figure", "not found", "introuvable", "cannot find"))
        if not found and not refusal:
            res["warnings"].append("The generated answer had no citations, so the passages are shown instead.")
            return res
        extra = ungrounded_numbers(text, ctx, facts or "")
        if extra:
            res["warnings"].append("The generated answer contained figures that are not in the sources (" + ", ".join(extra) + "), so the passages are shown instead.")
            return res
        res.update(mode="gemini", answer=text, used=[tags[t]["chunk_id"] for t in sorted(found) if t in tags])
        return res
    except Exception as e:
        res["warnings"].append(f"Gemini unavailable ({e}): showing the matching passages.")
        return res