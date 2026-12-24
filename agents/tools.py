"""Deterministic tools used by the agent nodes: no LLM here."""
import re
from collections import Counter
from datetime import date

from kb import eligibility as elig

from . import schema

MAX_ASKED = 18
DONE_WORDS = ("enough", "that's all", "thats all", "that is all", "show me", "show the programs", "assez", "ca suffit",
              "c'est tout", "cest tout", "stop asking", "go ahead", "montre", "done")
CONFIRM_WORDS = ("confirm", "choose", "chose", "apply", "go with", "take", "prefer", "pick", "select", "i want", "je veux",
                 "je choisis", "je confirme", "candidater", "postuler", "valide", "let's go with", "lets go with", "proceed with")
EDIT_WORDS = ("change my", "update my", "i made a mistake", "correct my", "modifier", "changer mon", "wrong profile", "edit my")


def age_from(birth_iso, today=None):
    try:
        y, m, d = map(int, birth_iso.split("-"))
    except (ValueError, AttributeError):
        return None
    t = today or date.today()
    return t.year - y - ((t.month, t.day) < (m, d))


def identity_profile(identity, today=None):
    """Profile fields that the verified identity gives for free (age, sex)."""
    data = (identity or {}).get("data", {})
    out = {}
    age = age_from(data.get("birth_date"), today)
    if age is not None and schema.coerce("age", age)[1] is None:
        out["age"] = age
    sx = str(data.get("sex", "")).strip().upper()[:1]
    if sx in ("F", "M"):
        out["sex"] = sx
    return out


def needs_counter(results):
    """How many still-open programs need each profile field (from their unknown hard rules)."""
    c = Counter()
    for r in results:
        if r["verdict"] != "unknown":
            continue
        for f in {n for x in r["unknown"] for n in x.get("needs", [])}:
            c[f] += 1
    return c


def ask_list(profile, results, asked, skipped, n=1):
    """The next profile fields to ask: the basics first, then what the open programs need most."""
    done = set(profile) | set(skipped)
    out = [f for f in schema.BASICS if f not in done and f not in asked]
    counts = needs_counter(results)
    out += [f for f, _ in counts.most_common() if f not in done and f not in asked and f in schema.BY_KEY and f not in out]
    return out[:n]


def fields_needed_for(program_id, results, extra_fields, profile, skipped):
    """What is still missing before a pack can be made for one program."""
    r = next(x for x in results if x["program_id"] == program_id)
    need = [f for x in r["unknown"] for f in x.get("needs", [])] + [f for f in extra_fields if f not in profile]
    return [f for f in dict.fromkeys(need) if f not in profile and f not in skipped and f in schema.BY_KEY]


def wants_done(text):
    t = schema.norm(text)
    return any(w in t for w in (schema.norm(x) for x in DONE_WORDS))


def parse_confirmation(text, ranked, kb_ids_aliases):
    """Program ids the user confirms in `text`, or [] if it is not a confirmation.
    ranked: the ranking list (to resolve '1 and 3'); kb_ids_aliases: function text -> ids mentioned by name."""
    t = schema.norm(text)
    intent = any(schema.norm(w) in t for w in CONFIRM_WORDS) or bool(re.fullmatch(r"[\d ,&]+|[\d ,&]+( and | et )[\d ,&]+", t))
    if not intent:
        return []
    ids = list(kb_ids_aliases(text))
    for n in re.findall(r"\b(\d{1,2})\b", t):
        i = int(n) - 1
        if 0 <= i < len(ranked) and ranked[i]["program_id"] not in ids:
            ids.append(ranked[i]["program_id"])
    if "all" in t.split() or "tous" in t.split() or "toutes" in t.split():
        ids = [r["program_id"] for r in ranked]
    open_ids = {r["program_id"] for r in ranked}
    return [i for i in ids if i in open_ids]


def wants_edit(text):
    t = schema.norm(text)
    return any(schema.norm(w) in t for w in EDIT_WORDS)


SEND_WORDS = ("send", "forward", "envoie", "envoyer", "envoi", "transmets")
EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def parse_send(text, packs, kb_ids_aliases):
    """('me@x.com', [program ids]) when the user asks to send prepared packs to an address, else None.
    Programs named in the message are used; with none named, every prepared pack is sent."""
    m = EMAIL_IN_TEXT.search(text or "")
    t = schema.norm(text)
    verb = any(re.search(r"\b" + re.escape(schema.norm(w)) + r"\b", t) for w in SEND_WORDS)
    mail_to = re.search(r"\b(?:e-?mail|mail)\b.*\b(?:to|a)\s+[^\s@]+@", (text or "").lower())       # "email the pack to x@y.com"
    if not m or not (verb or mail_to):
        return None
    named = [i for i in kb_ids_aliases(text) if i in packs]
    return m.group(0), (named or list(packs))


def said_yes(text):
    return schema.norm(text).strip(" .!") in ("yes", "y", "oui", "ok", "okay", "confirm", "send", "confirme", "envoie", "d accord")


QUESTION_STARTS = ("quel", "quels", "quelle", "quelles", "comment", "combien", "pourquoi", "quand", "est ce", "est-ce", "y a t il",
                   "peut on", "puis je", "what", "which", "how", "why", "when", "where", "who", "can i", "can we", "do i", "does", "is there",
                   "are there", "documents", "ch7al", "chno", "kifach", "fin ")


def looks_like_question(text):
    """A question about the programs (not an answer to the interview): a question mark, or it starts like a question."""
    raw = (text or "").strip()
    if not raw:
        return False
    t = schema.norm(raw)
    return "?" in raw or any(t == q or t.startswith(q + " ") for q in (schema.norm(x) for x in QUESTION_STARTS))