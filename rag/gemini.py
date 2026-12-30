"""Minimal Gemini API client over REST (standard library + numpy only, so nothing blocked by pip).
Models (checked against the Gemini API docs on 2026-11-25), all overridable with environment variables:
  GEMINI_MODEL        answers        default gemini-3.8-flash
  GEMINI_FAST_MODEL   query rewrite  default gemini-3.5-flash-lite
  GEMINI_EMBED_MODEL  embeddings     default gemini-embedding-2  (no taskType field: the task is a text prefix)
  GEMINI_EMBED_DIM    default 768
The API keys are read from GEMINI_API_KEYS (several, separated by commas), GEMINI_API_KEY or GOOGLE_API_KEY, from the environment or from a .env file in the project folder,
and sent in the x-goog-api-key header, never in a URL. With several keys the calls rotate between them, a key that hits its quota (429) rests for a minute
and a key the API rejects is dropped for the session. Keys are never shown anywhere.
Note: Google counts the free quota per Cloud PROJECT, so keys of the same project share one limit."""
import json, os, re, threading, time, urllib.error, urllib.request
from pathlib import Path



def load_dotenv(path=None):
    """Read KEY=value lines of a .env file into os.environ (never overrides a variable that is already set).
    Looks in the project root (the folder above rag/) and in the current folder."""
    paths = [Path(path)] if path else [Path(__file__).resolve().parent.parent / ".env", Path.cwd() / ".env"]
    for f in paths:
        try:
            lines = f.read_text(encoding="utf-8-sig").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.replace("export ", "", 1).strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            elif " #" in v:
                v = v.split(" #", 1)[0].strip()
            if k and v:
                os.environ.setdefault(k, v)


load_dotenv()
BASE = "https://generativelanguage.googleapis.com/v1beta/"
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
FAST_MODEL = os.environ.get("GEMINI_FAST_MODEL", "gemini-3.5-flash-lite")
EMBED_MODEL = os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-2")
EMBED_DIM = int(os.environ.get("GEMINI_EMBED_DIM", "768"))


class GeminiError(Exception):
    pass


def api_keys(explicit=None):
    """Every configured key, in order, without duplicates (explicit first, then GEMINI_API_KEYS, GEMINI_API_KEY, GOOGLE_API_KEY)."""
    out = []
    for raw in (explicit, os.environ.get("GEMINI_API_KEYS"), os.environ.get("GEMINI_API_KEY"), os.environ.get("GOOGLE_API_KEY")):
        for k in re.split(r"[,;\s]+", raw or ""):
            if k and k not in out:
                out.append(k)
    return out


def api_key(explicit=None):
    """The first key, or None. Callers use it as 'is a model available?'; the rotation happens inside _post."""
    keys = api_keys(explicit)
    return keys[0] if keys else None


_LOCK, _RR, _COOL, _DEAD = threading.Lock(), [0], {}, set()


def _ordered(key):
    """Keys in the order to try them: usable ones rotated round-robin first, then the ones resting (soonest back first). Dropped keys are left out."""
    pool = [k for k in api_keys(key) if k not in _DEAD]
    now = time.time()
    live = [k for k in pool if _COOL.get(k, 0) <= now]
    with _LOCK:
        start, _RR[0] = _RR[0], _RR[0] + 1
    if live:
        live = live[start % len(live):] + live[:start % len(live)]
    return live + sorted((k for k in pool if k not in live), key=lambda k: _COOL.get(k, 0))


def key_status():
    """-> {'configured': n, 'usable': m} (never the keys themselves), for a line like 'Modèle actif (2 clés)'."""
    pool = [k for k in api_keys() if k not in _DEAD]
    return {"configured": len(api_keys()), "usable": len([k for k in pool if _COOL.get(k, 0) <= time.time()])}


def _error_message(e):
    try:
        return json.loads(e.read().decode("utf-8"))["error"]["message"][:300]
    except Exception:
        return str(e.reason)[:300]


def _post(path, body, key, timeout=60, retries=3, essais=None):
    """POST JSON with retries on rate limits, server errors and dropped connections. essais: at most that many requests in all, whatever the number of keys, and
    no waiting between them (a caller with its own time budget). With several keys, a quota error (429) moves to the next key
    at once (no waiting until every key has been tried); a key the API rejects is dropped for the session."""
    data = json.dumps(body).encode("utf-8")
    keys = _ordered(key) or [key]
    if not keys[0]:
        raise GeminiError("no Gemini API key")
    i, attempt, parties = 0, 0, 0
    while True:
        k = keys[i % len(keys)]
        parties += 1
        dernier = essais is not None and parties >= essais
        req = urllib.request.Request(BASE + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": k})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            msg = _error_message(e)
            if e.code in (401, 403) or (e.code == 400 and "api key" in msg.lower()):
                _DEAD.add(k)
                keys = [x for x in keys if x != k]
                if not keys or dernier:
                    raise GeminiError(f"HTTP {e.code}: {msg}") from None
                continue
            if e.code == 429:
                _COOL[k] = time.time() + 60
            if e.code in (429, 500, 502, 503, 504) and attempt < retries + len(keys) - 1 and not dernier:
                i += 1
                if len(keys) == 1 or i % len(keys) == 0:       # every key tried: now wait
                    time.sleep(min(2 ** attempt * 2, 20))
                attempt += 1
                continue
            raise GeminiError(f"HTTP {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries and not dernier:
                time.sleep(min(2 ** attempt * 2, 20)); attempt += 1; continue
            raise GeminiError(f"network error: {type(e).__name__}") from None


def _text(out):
    block = (out.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise GeminiError(f"prompt blocked ({block})")
    cands = out.get("candidates") or []
    if not cands:
        raise GeminiError("empty response")
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        raise GeminiError(f"empty text (finishReason={cands[0].get('finishReason')})")
    return text


def generate(prompt, *, system=None, model=None, json_mode=False, key=None, max_tokens=2048, temperature=None, timeout=60, essais=None):
    """Text only: this client has no way to send an image (identity photos never leave the computer). timeout, essais: see _post."""
    key = api_key(key)
    if not key:
        raise GeminiError("no Gemini API key")
    cfg = {"maxOutputTokens": max_tokens}
    if json_mode: cfg["responseMimeType"] = "application/json"
    if temperature is not None: cfg["temperature"] = temperature
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": cfg}
    if system: body["systemInstruction"] = {"parts": [{"text": system}]}
    return _text(_post(f"models/{model or MODEL}:generateContent", body, key, timeout=timeout, essais=essais))


def _prepare(text, kind, model, title):
    if model.startswith("gemini-embedding-2"):  # task given as a prefix (documented format)
        return f"task: search result | query: {text}" if kind == "query" else f"title: {title or 'none'} | text: {text}"
    return text


def embed(text, kind, *, key=None, model=None, dim=None, title=None):
    """One normalised embedding (list of floats). kind: 'query' or 'document'."""
    import numpy as np
    key = api_key(key)
    if not key:
        raise GeminiError("no Gemini API key")
    model = model or EMBED_MODEL
    body = {"model": f"models/{model}", "content": {"parts": [{"text": _prepare(text, kind, model, title)}]},
            "outputDimensionality": dim or EMBED_DIM}
    if not model.startswith("gemini-embedding-2"):
        body["taskType"] = "RETRIEVAL_QUERY" if kind == "query" else "RETRIEVAL_DOCUMENT"
    out = _post(f"models/{model}:embedContent", body, key)
    vals = (out.get("embedding") or {}).get("values") or ((out.get("embeddings") or [{}])[0]).get("values")
    if not vals:
        raise GeminiError("no embedding in response")
    v = np.asarray(vals, dtype="float32")
    return (v / (np.linalg.norm(v) or 1.0)).tolist()