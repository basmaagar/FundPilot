"""Minimal Gemini API client over REST (standard library + numpy only, so nothing blocked by pip).
Models (checked against the Gemini API docs on 2026-11-25), all overridable with environment variables:
  GEMINI_MODEL        answers        default gemini-3.8-flash
  GEMINI_FAST_MODEL   query rewrite  default gemini-3.5-flash-lite
  GEMINI_EMBED_MODEL  embeddings     default gemini-embedding-2  (no taskType field: the task is a text prefix)
  GEMINI_EMBED_DIM    default 768
The API key is read from GEMINI_API_KEY (or GOOGLE_API_KEY), from the environment or from a .env file in the project folder, and sent in the x-goog-api-key header, never in a URL."""
import base64, json, os, time, urllib.error, urllib.request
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
VISION_MODEL = os.environ.get("GEMINI_VISION_MODEL", MODEL)   # reads single field crops (OCR fallback)


class GeminiError(Exception):
    pass


def api_key(explicit=None):
    return explicit or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or None


def _error_message(e):
    try:
        return json.loads(e.read().decode("utf-8"))["error"]["message"][:300]
    except Exception:
        return str(e.reason)[:300]


def _post(path, body, key, timeout=60, retries=3):
    """POST JSON with retries on rate limits, server errors and dropped connections."""
    data = json.dumps(body).encode("utf-8")
    for attempt in range(retries + 1):
        req = urllib.request.Request(BASE + path, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(min(2 ** attempt * 2, 20)); continue
            raise GeminiError(f"HTTP {e.code}: {_error_message(e)}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt < retries:
                time.sleep(min(2 ** attempt * 2, 20)); continue
            raise GeminiError(f"network error: {type(e).__name__}") from None
    raise GeminiError("unreachable")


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


def generate(prompt, *, system=None, model=None, json_mode=False, key=None, max_tokens=2048, temperature=None,
             images=None):
    """images: optional list of (mime_type, bytes) sent inline before the prompt (vision)."""
    key = api_key(key)
    if not key:
        raise GeminiError("no Gemini API key")
    cfg = {"maxOutputTokens": max_tokens}
    if json_mode: cfg["responseMimeType"] = "application/json"
    if temperature is not None: cfg["temperature"] = temperature
    parts = []
    for mime, data in images or []:
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode("ascii")}})
    parts.append({"text": prompt})
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": cfg}
    if system: body["systemInstruction"] = {"parts": [{"text": system}]}
    return _text(_post(f"models/{model or MODEL}:generateContent", body, key))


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