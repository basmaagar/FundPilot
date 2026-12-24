"""Compare OCR engines on your own cards, field by field.

    python -m tools.bench_ocr --in data/warped --gt data/ground_truth.json
    python -m tools.bench_ocr --variants tesseract,rapidocr,ensemble
    python -m tools.bench_ocr --variants ensemble,ensemble+gemini      (needs GEMINI_API_KEY; sends field crops)

Variants: tesseract, rapidocr, paddle, ensemble (= rapidocr + tesseract, best reading per field),
and any of them with "+gemini" (single low-confidence crops go to Gemini vision, capped per card side).

Prints one table (exact-match rate per field and variant), the MRZ check-digit pass rate, seconds per
card and Gemini calls. Saves data/ocr/benchmark.json and data/ocr/errors_<variant>.txt, so the
mistakes of each variant can be compared (send me errors_<variant>.txt to tune the next step).
"""
import argparse
import json
import time
from pathlib import Path

import cv2

from identity import ocr_extract as ocr


def load_cards(src, limit):
    cards = {"front": [], "back": []}
    for side in cards:
        for p in ocr.list_cards(Path(src), side)[:limit or None]:
            img = cv2.imread(str(p))
            if img is not None:
                cards[side].append((f"{side}/{p.name}", img))
    return cards


def run_variant(variant, cards, layout):
    engine, _, extra = variant.partition("+")
    fallback = None
    if extra == "gemini":
        from identity import ocr_fallback
        fallback = ocr_fallback.Fallback()
        if not fallback.key:
            raise SystemExit("Variant with +gemini needs GEMINI_API_KEY in the environment.")
    results, t0, calls = [], time.time(), 0
    for side, reader in (("front", ocr.read_front), ("back", ocr.read_back)):
        for name, img in cards[side]:
            if fallback:
                fallback.calls = 0
            try:
                res = reader(img, engine, layout, fallback)
            except Exception as e:                                  # one broken card must not stop the run
                print(f"  {variant}: {name} failed ({type(e).__name__}: {e})")
                res = {"side": side, "fields": {}, "flags": [f"failed: {e}"], "regions": {}}
            res["file"] = name
            results.append(res)
            calls += fallback.calls if fallback else 0
    ocr.crosscheck_with_mrz(results)
    n = max(1, sum(len(v) for v in cards.values()))
    backs = [r for r in results if r["side"] == "back"]
    mrz_ok = sum(1 for r in backs if r.get("mrz", {}).get("checks", {}).get("all"))
    return {"results": results, "seconds_per_card": (time.time() - t0) / n, "gemini_calls": calls,
            "mrz_all_ok": mrz_ok, "backs": len(backs)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="src", default="data/warped")
    ap.add_argument("--gt", default="data/ground_truth.json")
    ap.add_argument("--layout", default=None)
    ap.add_argument("--variants", default="tesseract,rapidocr,ensemble")
    ap.add_argument("--limit", type=int, default=0, help="only the first N cards per side (0 = all)")
    ap.add_argument("--out", default="data/ocr")
    args = ap.parse_args()

    layout = ocr.load_layout(args.layout)
    cards = load_cards(args.src, args.limit)
    print(f"{len(cards['front'])} front and {len(cards['back'])} back cards from {args.src}")
    gt = json.loads(Path(args.gt).read_text(encoding="utf-8")) if Path(args.gt).exists() else None
    if gt is None:
        print("(no ground truth file: only MRZ pass rate and speed will be reported)")

    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    runs, stats = {}, {}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for v in variants:
        print(f"\n== {v}")
        try:
            runs[v] = run_variant(v, cards, layout)
        except Exception as e:
            print(f"  skipped: {type(e).__name__}: {e}")
            continue
        if gt:
            stats[v], misses = ocr.score(runs[v]["results"], gt)
            (out / f"errors_{v.replace('+', '_')}.txt").write_text("\n".join(misses), encoding="utf-8")
    if not runs:
        return

    names = list(runs)
    keys = sorted({k for s in stats.values() for k in s})
    w = max(14, max(len(n) for n in names) + 2)
    print("\nexact-match rate per field")
    print(f"{'field':<28}" + "".join(f"{n:>{w}}" for n in names))
    for k in keys:
        row = f"{k[0] + '.' + k[1]:<28}"
        for n in names:
            s = stats.get(n, {}).get(k)
            row += f"{(s['exact'] / s['n'] if s else float('nan')):>{w}.0%}" if s else f"{'-':>{w}}"
        print(row)
    summary = {}
    for n in names:
        s = stats.get(n, {})
        total = sum(x["n"] for x in s.values())
        exact = sum(x["exact"] for x in s.values())
        sim = sum(x["sim"] for x in s.values())
        summary[n] = {"exact": exact / total if total else None, "similarity": sim / total if total else None,
                      "mrz_all_ok": runs[n]["mrz_all_ok"], "backs": runs[n]["backs"],
                      "seconds_per_card": round(runs[n]["seconds_per_card"], 2),
                      "gemini_calls": runs[n]["gemini_calls"]}
    print("-" * (28 + w * len(names)))
    for label, fmt, getter in (
            ("all fields exact", "{:.0%}", lambda m: m["exact"]),
            ("all fields similarity", "{:.2f}", lambda m: m["similarity"]),
            ("MRZ fully valid", None, lambda m: f"{m['mrz_all_ok']}/{m['backs']}"),
            ("seconds per card", "{:.1f}", lambda m: m["seconds_per_card"]),
            ("Gemini calls", "{}", lambda m: m["gemini_calls"])):
        row = f"{label:<28}"
        for n in names:
            v = getter(summary[n])
            row += f"{('-' if v is None else (v if fmt is None else fmt.format(v))):>{w}}"
        print(row)
    (out / "benchmark.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSaved {out / 'benchmark.json'}" + (f" and {out}/errors_<variant>.txt" if gt else ""))


if __name__ == "__main__":
    main()