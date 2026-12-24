"""Retrieval evaluation: recall@k and MRR over eval_set.jsonl. python -m rag.eval [--no-dense] [--k 5] [--misses]"""
import argparse, json, os
from .search import Retriever
def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--no-dense", action="store_true"); ap.add_argument("--misses", action="store_true")
    ap.add_argument("--provider", choices=["auto", "gemini", "local"], default="auto")
    a = ap.parse_args()
    R = Retriever(use_dense=not a.no_dense)
    rows = [json.loads(l) for l in open(os.path.join(os.path.dirname(__file__), "eval_set.jsonl"), encoding="utf-8") if l.strip()]
    hit1 = hitk = 0; mrr = 0.0; misses = []
    for r in rows:
        ids = [x["chunk_id"] for x in R.search(r["q"], a.k, provider=a.provider)]
        pos = next((i for i, c in enumerate(ids) if c in r["gold"]), None)
        if pos is not None:
            hitk += 1; mrr += 1 / (pos + 1); hit1 += pos == 0
        else: misses.append((r["q"], ids[:3]))
    n = len(rows)
    print(f"mode={'hybrid:' + '/'.join(R.available()) if R.available() and not a.no_dense else 'bm25'}  questions={n}  recall@1={hit1/n:.2f}  recall@{a.k}={hitk/n:.2f}  MRR={mrr/n:.2f}")
    if a.misses:
        for q, got in misses: print(" MISS:", q, "->", got)
if __name__ == "__main__": main()