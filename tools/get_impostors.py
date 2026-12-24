"""Download a sample of the LFW face dataset into data/impostors/ (photos of OTHER people).

Usage:
    python -m pip install scikit-learn
    python -m tools.get_impostors              # 300 faces, one per person where possible
    python -m tools.get_impostors --n 500

LFW (Labeled Faces in the Wild) is a public research dataset. The first run downloads about 230 MB.
"""
import argparse
from pathlib import Path

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--out", default="data/impostors")
    args = ap.parse_args()
    from sklearn.datasets import fetch_lfw_people

    lfw = fetch_lfw_people(color=True, resize=1.0, min_faces_per_person=1, slice_=(slice(0, 250), slice(0, 250)))
    imgs, ids = lfw.images, lfw.target
    rng = np.random.default_rng(0)
    first = {}
    for i in rng.permutation(len(ids)):                 # one photo per person first
        first.setdefault(int(ids[i]), int(i))
    order = list(first.values())
    order += [int(i) for i in rng.permutation(len(ids)) if int(i) not in set(order)]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for k, i in enumerate(order[: args.n]):
        img = imgs[i]
        img = (img * 255).astype("uint8") if img.dtype != np.uint8 and img.max() <= 1.0 else img.astype("uint8")
        cv2.imwrite(str(out / f"lfw_{k:04d}.jpg"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    print(f"{min(args.n, len(order))} faces saved in {out}")


if __name__ == "__main__":
    main()