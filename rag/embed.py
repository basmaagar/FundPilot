"""Embedding providers.
  gemini : Gemini embeddings over the API (needs GEMINI_API_KEY; nothing large to download)
  local  : multilingual-e5-small through onnxruntime (no torch). First use downloads ~470 MB into rag/models/e5-small.
           Needs: pip install onnxruntime tokenizers numpy"""
import os, urllib.request
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models", "e5-small")
BASE = "https://huggingface.co/intfloat/multilingual-e5-small/resolve/main/"
FILES = {"model.onnx": "onnx/model.onnx", "tokenizer.json": "tokenizer.json"}
def _remote_size(url):
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers["Content-Length"])
def _fetch(url, dst, retries=50):
    """Resumable download: keeps dst + '.part', resumes with HTTP Range after a dropped connection,
    and only renames to dst once the size matches the server's."""
    import time
    total = _remote_size(url); part = dst + ".part"
    for attempt in range(retries):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have >= total: break
        try:
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=30) as r, open(part, "ab" if have else "wb") as f:
                if have and r.status != 206: f.seek(0); f.truncate(); have = 0
                while True:
                    buf = r.read(1 << 20)
                    if not buf: break
                    f.write(buf); have += len(buf)
                    print(f"\r  {have/1e6:.0f} / {total/1e6:.0f} MB", end="", flush=True)
        except Exception as e:
            print(f"\n  connection problem ({type(e).__name__}), retrying in 3 s ({attempt+1}/{retries})")
            time.sleep(3)
    if os.path.getsize(part) != total:
        raise RuntimeError(f"download incomplete ({os.path.getsize(part)} of {total} bytes); run again to resume")
    os.replace(part, dst); print()
def download():
    os.makedirs(MODEL_DIR, exist_ok=True)
    for local, remote in FILES.items():
        dst = os.path.join(MODEL_DIR, local)
        url = BASE + remote
        if os.path.exists(dst):
            try:
                if os.path.getsize(dst) == _remote_size(url): continue
            except Exception:
                if os.path.getsize(dst) > 1_000_000: continue  # offline: trust a big file
            print("incomplete file, removing", local); os.remove(dst)
        print("downloading", remote, "...")
        _fetch(url, dst)
def available():
    return all(os.path.exists(os.path.join(MODEL_DIR, f)) and not os.path.exists(os.path.join(MODEL_DIR, f) + ".part") for f in FILES)
class Embedder:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.sess = ort.InferenceSession(os.path.join(MODEL_DIR, "model.onnx"), providers=["CPUExecutionProvider"])
        self.names = {i.name for i in self.sess.get_inputs()}
        self.tok = Tokenizer.from_file(os.path.join(MODEL_DIR, "tokenizer.json"))
        self.tok.enable_truncation(max_length=512)
        self.tok.enable_padding()
    def _encode(self, texts, bs=8):
        out = []
        for i in range(0, len(texts), bs):
            enc = self.tok.encode_batch(texts[i:i + bs])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.names: feed["token_type_ids"] = np.zeros_like(ids)
            h = self.sess.run(None, feed)[0]
            m = mask[..., None].astype(np.float32)
            v = (h * m).sum(1) / m.sum(1)
            out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
        return np.vstack(out)
    def passages(self, texts): return self._encode(["passage: " + t for t in texts])
    def queries(self, texts): return self._encode(["query: " + t for t in texts])


class GeminiEmbedder:
    """Same interface as the local Embedder, backed by the Gemini API."""
    def __init__(self, key=None):
        from . import gemini
        self.g, self.key = gemini, gemini.api_key(key)
        if not self.key:
            raise self.g.GeminiError("no Gemini API key")
    def passages(self, texts, titles=None, progress=None):
        import time
        out = []
        for i, t in enumerate(texts):
            out.append(self.g.embed(t, "document", key=self.key, title=(titles[i] if titles else None)))
            if progress: progress(i + 1, len(texts))
            time.sleep(0.15)  # stay under per-minute rate limits
        return np.asarray(out, dtype="float32")
    def queries(self, texts):
        return np.asarray([self.g.embed(t, "query", key=self.key) for t in texts], dtype="float32")


def get_embedder(provider, key=None):
    if provider == "gemini": return GeminiEmbedder(key)
    if provider == "local": return Embedder()
    raise ValueError("provider must be 'gemini' or 'local'")