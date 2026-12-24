"""Does the person in a selfie match the portrait printed on the CIN?

Usage:
    python -m identity.face_match                       # evaluate and pick a threshold
    python -m identity.face_match --check selfie.jpg    # verify one photo with the saved threshold
    python -m identity.face_match --backend insightface # more accurate model (needs: pip install insightface onnxruntime)

Folders (all under data/, which is git-ignored):
    data/warped/front/   warped front of the CIN       (output of card_detect.py)
    data/selfies/        photos of the card owner      -> "genuine" scores
    data/impostors/      photos of OTHER people (e.g. an LFW download, subfolders allowed)
                                                       -> "impostor" scores
Output:
    data/face/id_embedding.npy   the enrolled ID face
    data/face/threshold.json     chosen threshold with its FAR / FRR / EER
    data/face/scores.csv         every score, for your report
    data/face/scores.png         genuine vs impostor histogram (if matplotlib is installed)

Backends:
    opencv       (default) YuNet + SFace. Needs nothing but OpenCV; the two small model files
                 are downloaded to data/models/ on first use.
    insightface  RetinaFace + ArcFace (buffalo_l). More accurate, but on Windows it needs the
                 Microsoft C++ Build Tools to install.

Scores are cosine similarities (higher = more alike). The threshold is chosen from YOUR data,
so the quality of the result depends on how many selfies and impostor faces you provide.
"""
import argparse
import csv
import json
import urllib.request
from pathlib import Path

import cv2
import numpy as np

EXTS = {".jpg", ".jpeg", ".png", ".webp"}
DATA = Path("data")
MODEL_DIR = DATA / "models"
OUT_DIR = DATA / "face"
MAX_SIDE = 1280

MODEL_FILES = {
    "yunet": ("face_detection_yunet_2023mar.onnx",
              "https://github.com/opencv/opencv_zoo/raw/main/models/"
              "face_detection_yunet/face_detection_yunet_2023mar.onnx"),
    "sface": ("face_recognition_sface_2021dec.onnx",
              "https://github.com/opencv/opencv_zoo/raw/main/models/"
              "face_recognition_sface/face_recognition_sface_2021dec.onnx"),
}


# ================================================================ backends
def ensure_model(key: str) -> str:
    name, url = MODEL_FILES[key]
    path = MODEL_DIR / name
    if not path.exists() or path.stat().st_size < 100_000:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {name} ...")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
                f.write(r.read())
        except Exception as e:                      # network, proxy, ...
            raise SystemExit(f"Could not download {name}: {e}\nDownload it by hand from\n  {url}\n"
                             f"and save it as {path}")
        if path.stat().st_size < 100_000:
            path.unlink()
            raise SystemExit(f"{name} did not download correctly. Download it by hand from\n  {url}"
                             f"\nand save it as {path}")
    return str(path)


class OpenCVFaces:
    name = "opencv-sface"
    default_threshold = 0.363           # value recommended by the SFace authors

    def __init__(self):
        if not hasattr(cv2, "FaceDetectorYN"):
            raise SystemExit("This OpenCV is too old (need 4.5.4+). Run: pip install -U opencv-python")
        self.detector = cv2.FaceDetectorYN.create(ensure_model("yunet"), "", (320, 320), 0.6, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(ensure_model("sface"), "")

    def embed(self, img):
        """(unit-length embedding, detection score) of the biggest face, or None."""
        h, w = img.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(img)
        if faces is None or len(faces) == 0:
            return None
        face = max(faces, key=lambda f: f[2] * f[3])
        feat = self.recognizer.feature(self.recognizer.alignCrop(img, face)).flatten()
        return feat / (np.linalg.norm(feat) + 1e-9), float(face[-1])


class InsightFaces:
    name = "insightface-arcface"
    default_threshold = 0.30

    def __init__(self):
        from insightface.app import FaceAnalysis
        self.app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
        self.app.prepare(ctx_id=-1, det_size=(640, 640))

    def embed(self, img):
        faces = self.app.get(img)
        if not faces:
            return None
        f = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
        return np.asarray(f.normed_embedding, dtype="float32"), float(f.det_score)


BACKENDS = {"opencv": OpenCVFaces, "insightface": InsightFaces}


# ================================================================ images
def list_images(folder: Path):
    if not folder.exists():
        return []
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in EXTS)


def load(path: Path):
    img = cv2.imread(str(path))
    if img is None:
        return None
    s = MAX_SIDE / max(img.shape[:2])
    return cv2.resize(img, None, fx=s, fy=s) if s < 1 else img


def embed_selfie(backend, path: Path):
    img = load(path)
    return backend.embed(img) if img is not None else None


def embed_id_card(backend, card):
    """The portrait is small and low quality on the card: look at the left part, enlarged."""
    h, w = card.shape[:2]
    left = card[:, : int(0.55 * w)]
    for img in (cv2.resize(left, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC),
                cv2.resize(left, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC), card):
        out = backend.embed(img)
        if out is not None:
            return out
    return None


# ================================================================ metrics
def far_frr(genuine, impostor, t):
    far = float(np.mean(impostor >= t)) if len(impostor) else float("nan")
    frr = float(np.mean(genuine < t)) if len(genuine) else float("nan")
    return far, frr


def pick_threshold(genuine, impostor):
    """Threshold where FAR and FRR are closest (the equal error rate point).

    Candidates sit halfway between neighbouring scores; if several are equally good
    (e.g. a clean gap between the two groups) the middle one is used."""
    s = np.unique(np.concatenate([genuine, impostor]))
    cands = np.concatenate([[s[0] - 1e-3], (s[:-1] + s[1:]) / 2, [s[-1] + 1e-3]])
    keys = []
    for t in cands:
        far, frr = far_frr(genuine, impostor, t)
        keys.append((abs(far - frr), max(far, frr)))
    best = min(keys)
    t = float(np.median([c for c, k in zip(cands, keys) if k == best]))
    far, frr = far_frr(genuine, impostor, t)
    return t, far, frr, (far + frr) / 2


def threshold_for_far(impostor, genuine, target=0.01):
    """Smallest threshold that keeps FAR at or below the target."""
    for t in np.unique(np.concatenate([impostor, [1.0]])):
        if float(np.mean(impostor >= t + 1e-9)) <= target:
            return float(t) + 1e-6, far_frr(genuine, impostor, float(t) + 1e-6)[1]
    return 1.0, 1.0


def robust_id_embedding(embs, min_agree=0.45):
    """Average the card-portrait embeddings, ignoring outliers (wrong crop, upside-down face, hologram...).

    The embedding closest to all others (the medoid) is the reference; photos with a cosine below
    `min_agree` to it are dropped. Returns (unit embedding, boolean mask of the photos kept)."""
    embs = np.asarray(embs)
    if len(embs) < 3:
        keep = np.ones(len(embs), bool)
    else:
        medoid = embs[np.argmax((embs @ embs.T).mean(axis=1))]
        keep = (embs @ medoid) >= min_agree
        if keep.sum() < max(3, len(embs) // 3):            # too few agree: do not trust the filter
            keep = np.ones(len(embs), bool)
    emb = embs[keep].mean(axis=0)
    return emb / (np.linalg.norm(emb) + 1e-9), keep


# ================================================================ evaluate
def evaluate(args, backend):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fronts = list_images(DATA / "warped" / "front")
    if not fronts:
        raise SystemExit("No warped front cards in data/warped/front. Run card_detect.py first.")

    # 1. enrol the ID portrait (average over every photo of the card)
    id_embs, id_names = [], []
    for p in fronts:
        card = cv2.imread(str(p))
        out = embed_id_card(backend, card) if card is not None else None
        if out is None:
            print(f"  no face found on {p.name}")
        else:
            id_embs.append(out[0])
            id_names.append(p.name)
    if not id_embs:
        raise SystemExit("No face could be found on any card. Check that data/warped/front is clean.")
    id_embs = np.array(id_embs)
    id_emb, keep = robust_id_embedding(id_embs, args.id_min_agree)
    np.save(OUT_DIR / "id_embedding.npy", id_emb)
    dropped = [n for n, k in zip(id_names, keep) if not k]
    kept = id_embs[keep]
    print(f"ID portrait: face found on {len(id_embs)}/{len(fronts)} card photos; "
          f"{int(keep.sum())} agree and are used (min cosine between them {(kept @ kept.T).min():.2f}).")
    if dropped:
        print(f"  ignored as outliers: {', '.join(dropped)}")

    # 2. genuine scores
    rows, genuine, missing = [], [], 0
    for p in list_images(DATA / "selfies"):
        out = embed_selfie(backend, p)
        if out is None:
            missing += 1
            print(f"  no face found in selfie {p.name}")
            continue
        s = float(out[0] @ id_emb)
        genuine.append(s)
        rows.append(("genuine", str(p), round(s, 4)))
    genuine = np.array(genuine)

    # 3. impostor scores
    impostor, imp_missing = [], 0
    imp_files = list_images(DATA / "impostors")
    if args.max_impostors:
        imp_files = imp_files[: args.max_impostors]
    for p in imp_files:
        out = embed_selfie(backend, p)
        if out is None:
            imp_missing += 1
            continue
        s = float(out[0] @ id_emb)
        impostor.append(s)
        rows.append(("impostor", str(p), round(s, 4)))
    impostor = np.array(impostor)

    with open(OUT_DIR / "scores.csv", "w", newline="") as f:
        csv.writer(f).writerows([("group", "file", "cosine")] + rows)

    print(f"\nbackend: {backend.name}")
    if len(genuine):
        print(f"Genuine   (selfies vs ID): n={len(genuine):<4} mean {genuine.mean():.2f}  "
              f"min {genuine.min():.2f}  max {genuine.max():.2f}   [{missing} without a face]")
    else:
        print("No usable selfies in data/selfies/")
    if len(impostor):
        print(f"Impostors (others vs ID):  n={len(impostor):<4} mean {impostor.mean():.2f}  "
              f"max {impostor.max():.2f}   [{imp_missing} without a face]")
    else:
        print("No usable impostor faces in data/impostors/")

    result = {"backend": backend.name, "n_genuine": int(len(genuine)), "n_impostor": int(len(impostor))}
    if len(genuine) and len(impostor):
        t, far, frr, eer = pick_threshold(genuine, impostor)
        t1, frr1 = threshold_for_far(impostor, genuine, 0.01)
        print(f"\nEqual-error threshold {t:.3f}:  FAR {far:.1%}  FRR {frr:.1%}  (EER about {eer:.1%})")
        print(f"Threshold for FAR <= 1%:  {t1:.3f}  ->  FRR {frr1:.1%}")
        if len(impostor) < 100:
            print(f"  note: with {len(impostor)} impostor faces, FAR cannot be measured below "
                  f"{1 / len(impostor):.1%}. Add more faces to data/impostors/.")
        if len(genuine) < 20:
            print(f"  note: only {len(genuine)} genuine selfies, so FRR is rough. Take more with "
                  f"varied light, distance and glasses.")
        result.update(threshold=round(t, 4), far=round(far, 4), frr=round(frr, 4), eer=round(eer, 4),
                      threshold_far_1pct=round(t1, 4), frr_at_far_1pct=round(frr1, 4))
        plot(genuine, impostor, t)
    else:
        result["threshold"] = backend.default_threshold
        print(f"\nNeed both selfies and impostor faces to choose a threshold. "
              f"Using the default {backend.default_threshold} for now.")
    (OUT_DIR / "threshold.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\nSaved results in {OUT_DIR}/")


def plot(genuine, impostor, t):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    bins = np.linspace(min(genuine.min(), impostor.min()) - 0.05, max(genuine.max(), impostor.max()) + 0.05, 40)
    plt.figure(figsize=(7, 3.5))
    plt.hist(impostor, bins, alpha=0.6, label="impostors", color="tab:red")
    plt.hist(genuine, bins, alpha=0.6, label="genuine (selfies)", color="tab:green")
    plt.axvline(t, color="k", linestyle="--", label=f"threshold {t:.2f}")
    plt.xlabel("cosine similarity to the ID portrait")
    plt.ylabel("photos")
    plt.legend()
    plt.tight_layout()
    plt.savefig(OUT_DIR / "scores.png", dpi=150)
    plt.close()


# ================================================================ check one photo
def check(args, backend):
    emb_path, th_path = OUT_DIR / "id_embedding.npy", OUT_DIR / "threshold.json"
    if not emb_path.exists():
        raise SystemExit("Run `python -m identity.face_match` first so the ID face is enrolled.")
    id_emb = np.load(emb_path)
    th = args.threshold
    if th is None:
        info = json.loads(th_path.read_text()) if th_path.exists() else {}
        th = info.get("threshold", backend.default_threshold)
    out = embed_selfie(backend, Path(args.check))
    if out is None:
        raise SystemExit("No face found in that photo.")
    s = float(out[0] @ id_emb)
    print(f"similarity {s:.3f}  threshold {th:.3f}  ->  {'MATCH' if s >= th else 'NO MATCH'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=list(BACKENDS), default="opencv")
    ap.add_argument("--check", metavar="PHOTO", help="verify one photo instead of evaluating")
    ap.add_argument("--threshold", type=float, help="override the saved threshold (with --check)")
    ap.add_argument("--id-min-agree", type=float, default=0.45,
                    help="card photos whose portrait differs more than this from the typical one are ignored")
    ap.add_argument("--max-impostors", type=int, default=0, help="use only the first N impostor photos")
    args = ap.parse_args()
    backend = BACKENDS[args.backend]()
    (check if args.check else evaluate)(args, backend)


if __name__ == "__main__":
    main()