"""Build dense embeddings for kb/chunks.jsonl (run after kb/build_chunks.py).
  python -m rag.build_index --provider gemini     (needs GEMINI_API_KEY; recommended on an unstable connection)
  python -m rag.build_index --provider local      (downloads the e5 model once, resumable)
Writes rag/index/<provider>.npy and <provider>.json (hash of the chunks, model, dimension)."""
import argparse, json, os
import numpy as np
from .search import load_chunks, chunks_hash, index_paths, INDEX_DIR
from . import embed, gemini
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--provider", choices=["gemini", "local"], default="gemini")
    a = ap.parse_args()
    ch = load_chunks()
    if a.provider == "local": embed.download()  # verifies sizes, resumes partial files
    emb = embed.get_embedder(a.provider)
    titles = [c["text"].split("\n", 1)[0] for c in ch]
    texts = [c["text"] for c in ch]
    if a.provider == "gemini":
        E = emb.passages(texts, titles, progress=lambda i, n: print(f"\r  {i}/{n}", end="", flush=True)); print()
        meta = {"model": gemini.EMBED_MODEL, "dim": int(E.shape[1])}
    else:
        E = emb.passages(texts); meta = {"model": "multilingual-e5-small", "dim": int(E.shape[1])}
    os.makedirs(INDEX_DIR, exist_ok=True)
    npy, js = index_paths(a.provider)
    np.save(npy, E); json.dump({**meta, "hash": chunks_hash(ch), "chunks": len(ch)}, open(js, "w"))
    print("embedded", E.shape, "->", npy)
if __name__ == "__main__": main()