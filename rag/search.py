"""Hybrid retrieval over kb/chunks.jsonl: BM25 + dense embeddings (Gemini or local), fused with reciprocal
rank fusion, metadata filters and citations. Usage: python -m rag.search "question" [--program intelaka] [--k 5]"""
import argparse, hashlib, json, os, sys
import numpy as np
from .bm25 import BM25
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHUNKS = os.path.join(ROOT, "kb", "chunks.jsonl")
INDEX_DIR = os.path.join(ROOT, "rag", "index")
PROVIDERS = ("gemini", "local")
def load_chunks():
    with open(CHUNKS, encoding="utf-8") as f: return [json.loads(l) for l in f if l.strip()]
def chunks_hash(chunks):
    return hashlib.sha1("".join(c["chunk_id"] + c["text"] for c in chunks).encode("utf-8")).hexdigest()
def index_paths(provider):
    return os.path.join(INDEX_DIR, provider + ".npy"), os.path.join(INDEX_DIR, provider + ".json")
class Retriever:
    def __init__(self, use_dense=True):
        self.chunks = load_chunks()
        self.bm25 = BM25([c["text"] for c in self.chunks])
        self.dense, self.stale, self._local = {}, [], None
        h = chunks_hash(self.chunks)
        for prov in PROVIDERS if use_dense else ():
            npy, js = index_paths(prov)
            if os.path.exists(npy) and os.path.exists(js):
                if json.load(open(js)).get("hash") == h: self.dense[prov] = np.load(npy)
                else: self.stale.append(prov)
    def available(self):
        return list(self.dense)
    def _allowed(self, c, f):
        if f.get("program_id") and c["program_id"] not in f["program_id"]: return False
        if f.get("section") and c["section"] not in f["section"]: return False
        if f.get("sector") and (f["sector"] in c["sectors_excluded"] or ("all" not in c["sectors_included"] and f["sector"] not in c["sectors_included"])): return False
        if f.get("applicant_type") and f["applicant_type"] not in c["applicant_types"]: return False
        return True
    def _query_vector(self, prov, query, key):
        if prov == "gemini":
            from .gemini import api_key
            if not api_key(key): return None
            from .embed import GeminiEmbedder
            return GeminiEmbedder(key).queries([query])[0]
        from . import embed
        if not embed.available(): return None
        if self._local is None: self._local = embed.Embedder()
        return self._local.queries([query])[0]
    def search_ex(self, query, k=5, filters=None, rrf_k=60, key=None, provider="auto"):
        """Returns (hits, info). info = {mode, provider, dense_error}."""
        f = filters or {}
        idx = [i for i, c in enumerate(self.chunks) if self._allowed(c, f)]
        s = self.bm25.scores(query)
        rankings = [sorted((i for i in idx if s[i] > 0), key=lambda i: -s[i])]
        info = {"mode": "bm25", "provider": None, "dense_error": None}
        for prov in (PROVIDERS if provider == "auto" else (provider,)):
            if prov not in self.dense: continue
            try:
                q = self._query_vector(prov, query, key)
            except Exception as e:
                info["dense_error"] = f"{prov}: {e}"; continue
            if q is None: continue
            d = self.dense[prov] @ q
            rankings.append(sorted(idx, key=lambda i: -d[i])[:30])
            info.update(mode="hybrid", provider=prov); break
        fused = {}
        for r in rankings:
            for rank, i in enumerate(r): fused[i] = fused.get(i, 0) + 1 / (rrf_k + rank + 1)
        top = sorted(fused, key=lambda i: -fused[i])[:k]
        keys = ("chunk_id", "program_id", "section", "text", "sources", "last_checked", "verification")
        return [{"score": round(fused[i], 4), **{x: self.chunks[i].get(x) for x in keys}} for i in top], info
    def search(self, query, k=5, filters=None, rrf_k=60, key=None, provider="auto"):
        return self.search_ex(query, k, filters, rrf_k, key, provider)[0]
def format_citation(r):
    return "; ".join(f'{s["title"]} ({s["date"]}) {s["url"]}' for s in r["sources"])
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query"); ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--program"); ap.add_argument("--section"); ap.add_argument("--sector"); ap.add_argument("--applicant-type")
    ap.add_argument("--provider", choices=["auto", "gemini", "local"], default="auto")
    a = ap.parse_args()
    f = {"program_id": [a.program] if a.program else None, "section": [a.section] if a.section else None,
         "sector": a.sector, "applicant_type": a.applicant_type}
    R = Retriever()
    hits, info = R.search_ex(a.query, a.k, {k: v for k, v in f.items() if v}, provider=a.provider)
    print(f"[mode: {info['mode']}" + (f" / {info['provider']}" if info["provider"] else "") + "]" + (f" dense problem: {info['dense_error']}" if info["dense_error"] else "")
          + (f" stale index: {R.stale}" if R.stale else ""))
    for r in hits:
        print(f'\n{r["score"]}  {r["chunk_id"]}  [{r["verification"]}] (checked {r["last_checked"]})\n{r["text"][:300]}\n  sources: {format_citation(r)[:200]}')