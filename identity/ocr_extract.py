"""Read the fields of warped CIN photos, each from its own mapped region of the card.

Usage:
    python -m identity.ocr_extract --show-layout                     # draw the field boxes on your cards (no OCR)
    python -m identity.ocr_extract --gt data/ground_truth.json       # read everything and score it
    python -m identity.ocr_extract --engine tesseract --debug        # other engine, annotated images
    python -m identity.ocr_extract --write-layout                    # save the built-in map as layout.json

How it works:
  * The field map (LAYOUT) says where every value sits on the warped card, as fractions of the
    card's width and height. Which box a text comes from decides which field it is, so the
    last name can no longer be mistaken for the first name.
  * Each box is cropped, enlarged and read on its own, then cleaned according to its kind
    (date, CIN number, name, ...).
  * The back also has an MRZ (3 lines of 30 characters) that is verified with the ICAO check
    digits. It gives name, birth date, sex, expiry date, card and CIN numbers, and is used to
    cross-check or correct the values read from the boxes.

The built-in map was measured on a specimen CIN. Check it on YOUR cards with --show-layout and
adjust it with tools/calibrate_layout.py (draw the boxes with the mouse) or by editing layout.json.

Engines:
    paddle     (default)  pip install paddleocr paddlepaddle
    tesseract             pip install pytesseract   + install the Tesseract program itself

Input:  data/warped/front/*.jpg and data/warped/back/*.jpg   (output of card_detect.py)
Output: data/ocr/results.json   one entry per photo, every field with value / confidence / flags
        data/ocr_debug/         (with --debug) photos with the boxes and what was read in each
"""
import argparse
import difflib
import functools
import json
import os
import re
import unicodedata
from datetime import date
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np

# Paddle 3.x crashes on many Windows CPUs inside its oneDNN backend
# ("ConvertPirAttribute2RuntimeAttribute not support ..."): switch that backend off.
os.environ.setdefault("FLAGS_use_mkldnn", "0")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")   # skip the startup web check

VERSION = "ocr_extract v5 (field map + MRZ cross-check + RapidOCR + Gemini crop fallback)"   # v4.1: line-3 repair, 180 retry
EXTS = {".jpg", ".jpeg", ".png", ".webp"}
LAYOUT_FILE = Path("layout.json")

# ================================================================ field map
# box = [x0, y0, x1, y1] as fractions of the warped card (0 = left/top, 1 = right/bottom).
LAYOUT = {
    "front": {
        "last_name":   {"box": [0.37, 0.225, 0.56, 0.305], "kind": "name"},
        "first_name":  {"box": [0.37, 0.345, 0.56, 0.405], "kind": "name"},
        "birth_date":  {"box": [0.585, 0.38, 0.75, 0.455], "kind": "date"},
        "birth_place": {"box": [0.37, 0.495, 0.64, 0.575], "kind": "place"},
        "cin_number":  {"box": [0.115, 0.90, 0.30, 0.985], "kind": "cin"},
        "expiry_date": {"box": [0.685, 0.875, 0.85, 0.955], "kind": "date"},
    },
    "back": {
        "cin_number":          {"box": [0.05, 0.015, 0.195, 0.095], "kind": "cin"},
        "civil_status_number": {"box": [0.365, 0.015, 0.575, 0.095], "kind": "civil"},
        "card_number":         {"box": [0.83, 0.02, 0.99, 0.11], "kind": "number"},
        "sex":                 {"box": [0.90, 0.17, 0.95, 0.25], "kind": "sex"},
        "father_name":         {"box": [0.01, 0.25, 0.42, 0.312], "kind": "parent"},
        "mother_name":         {"box": [0.01, 0.314, 0.40, 0.385], "kind": "parent"},
        "address":             {"box": [0.01, 0.505, 0.80, 0.595], "kind": "text"},
        "mrz_line1":           {"box": [0.02, 0.655, 0.99, 0.745], "kind": "mrz"},
        "mrz_line2":           {"box": [0.02, 0.745, 0.99, 0.83], "kind": "mrz"},
        "mrz_line3":           {"box": [0.02, 0.83, 0.99, 0.93], "kind": "mrz"},
    },
}


def load_layout(path=None):
    path = Path(path) if path else LAYOUT_FILE
    if path.exists():
        layout = json.loads(path.read_text(encoding="utf-8"))
        for side in ("front", "back"):                  # fields missing from the file use the default
            merged = dict(LAYOUT[side])
            merged.update(layout.get(side, {}))
            layout[side] = merged
        print(f"Using field map from {path}")
        return layout
    return LAYOUT


# ================================================================ OCR engines
def _item(text, conf, x0, y0, x1, y1):
    return {"text": str(text), "conf": float(conf), "x0": float(x0), "y0": float(y0),
            "x1": float(x1), "y1": float(y1)}


_PADDLE = None


def ocr_paddle(img, kind=None, lang="en"):
    global _PADDLE
    if _PADDLE is None:
        from paddleocr import PaddleOCR
        if hasattr(PaddleOCR, "predict"):               # PaddleOCR 3.x
            _PADDLE = PaddleOCR(lang=lang, use_doc_orientation_classify=False,
                                use_doc_unwarping=False, use_textline_orientation=False,
                                enable_mkldnn=False)
        else:                                           # PaddleOCR 2.x
            _PADDLE = PaddleOCR(lang=lang, use_angle_cls=False, show_log=False,
                                enable_mkldnn=False)
    items = []
    if hasattr(_PADDLE, "predict"):
        try:
            results = list(_PADDLE.predict(img))
        except (NotImplementedError, ValueError) as e:
            raise RuntimeError(
                "PaddleOCR crashed inside Paddle (a paddlepaddle/paddleocr version problem, "
                "not your photo). Run again with:  --engine tesseract") from e
        for res in results:
            polys = res["rec_polys"] if "rec_polys" in res else res["dt_polys"]
            for t, s, poly in zip(res["rec_texts"], res["rec_scores"], polys):
                p = np.array(poly)
                items.append(_item(t, s, p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()))
    else:
        out = _PADDLE.ocr(img, cls=False)
        for poly, (t, s) in (out[0] or []):
            p = np.array(poly)
            items.append(_item(t, s, p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()))
    return items


MRZ_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<"
WHITELIST = {"mrz": MRZ_CHARS, "mrz_block": MRZ_CHARS, "date": "0123456789/.-",
             "cin": "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
             "number": "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", "sex": "MF"}


def _tesseract_data(tess, gray, lang, cfg):
    """pytesseract.image_to_data(..., DICT) through the program's stdin and stdout: pytesseract itself writes the picture in a temporary file."""
    import shlex
    import subprocess
    png = cv2.imencode(".png", gray)[1].tobytes()
    cmd = [tess.tesseract_cmd, "stdin", "stdout", "-l", lang, "-c", "tessedit_create_tsv=1", *shlex.split(cfg)]
    args = {k: v for k, v in tess.subprocess_args().items() if k not in ("stdin", "stdout", "stderr")}
    try:
        p = subprocess.run(cmd, input=png, capture_output=True, **args)
    except FileNotFoundError:
        raise tess.TesseractNotFoundError() from None
    if p.returncode:
        raise tess.TesseractError(p.returncode, tess.get_errors(p.stderr))
    return tess.file_to_dict(p.stdout.decode("utf-8").replace("\r\n", "\n"), "\t", -1) or {"text": []}


def ocr_tesseract(img, kind=None, lang="eng"):
    import shutil
    import pytesseract
    default_win = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if shutil.which("tesseract") is None and default_win.exists():
        pytesseract.pytesseract.tesseract_cmd = str(default_win)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    psm = 6 if kind == "mrz_block" else 10 if kind == "sex" else 7
    cfg = f"--psm {psm}"
    if kind in WHITELIST:
        cfg += f" -c tessedit_char_whitelist={WHITELIST[kind]}"
    d = _tesseract_data(pytesseract.pytesseract, gray, lang, cfg)
    items = []
    for i, t in enumerate(d["text"]):
        if t.strip() and float(d["conf"][i]) >= 0:
            x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
            items.append(_item(t.strip(), float(d["conf"][i]) / 100, x, y, x + w, y + h))
    return items


_RAPID = None
_MRZ_ALIASES = str.maketrans({"«": "<", "‹": "<", "〈": "<", "《": "<"})


def ocr_rapidocr(img, kind=None, lang=None):
    """RapidOCR = the PP-OCR models run by ONNX Runtime (no Paddle, no torch). Package choice:
    rapidocr_onnxruntime (models inside the wheel, works offline) or rapidocr (v3, downloads models)."""
    global _RAPID
    if _RAPID is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _RAPID = ("old", RapidOCR())
        except ImportError:
            from rapidocr import RapidOCR
            _RAPID = ("new", RapidOCR())
    version, eng = _RAPID
    if version == "old":
        out, _ = eng(img)
        found = [(b, t, s) for b, t, s in (out or [])]
    else:
        res = eng(img)
        found = list(zip(res.boxes, res.txts, res.scores)) if res is not None and res.boxes is not None else []
    items = []
    for box, text, score in found:
        text = str(text).translate(_MRZ_ALIASES)
        if kind in WHITELIST:                    # RapidOCR has no whitelist option: apply it afterwards
            text = "".join(c for c in text.upper() if c in WHITELIST[kind])
        if not text.strip():
            continue
        pts = np.array(box, dtype=float)
        items.append(_item(text, float(score), pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()))
    return items


ENGINES = {"paddle": ocr_paddle, "tesseract": ocr_tesseract, "rapidocr": ocr_rapidocr}
ENSEMBLE = ("rapidocr", "tesseract")        # "ensemble" runs these and keeps the better reading per field


def engine_available(name):
    try:
        if name == "rapidocr":
            ocr_rapidocr(np.full((40, 120, 3), 255, np.uint8))
        elif name == "tesseract":
            ocr_tesseract(np.full((40, 120, 3), 255, np.uint8))
        elif name == "paddle":
            return _PADDLE is not None or __import__("importlib").util.find_spec("paddleocr") is not None
        return True
    except Exception:
        return False


@functools.lru_cache(maxsize=None)
def engine_names(engine):
    """'ensemble' -> the engines that work on this machine; any other name -> itself."""
    if engine != "ensemble":
        return [engine]
    names = [n for n in ENSEMBLE if engine_available(n)]
    if not names:
        raise RuntimeError("no OCR engine works (install rapidocr_onnxruntime or Tesseract)")
    return names


def to_rows(items, height, tol=0.025):
    """Group word items into text rows, top to bottom, words left to right."""
    rows = []
    for it in sorted(items, key=lambda i: (i["y0"] + i["y1"]) / 2):
        cy = (it["y0"] + it["y1"]) / 2
        if rows and abs(cy - rows[-1]["cy"]) < tol * height:
            rows[-1]["items"].append(it)
            rows[-1]["cy"] = float(np.mean([(i["y0"] + i["y1"]) / 2 for i in rows[-1]["items"]]))
        else:
            rows.append({"cy": cy, "items": [it]})
    for r in rows:
        r["items"].sort(key=lambda i: i["x0"])
        r["text"] = " ".join(i["text"] for i in r["items"])
        r["conf"] = float(np.mean([i["conf"] for i in r["items"]]))
    return rows


# ================================================================ reading one region
def crop_box(img, box):
    H, W = img.shape[:2]
    x0, y0, x1, y1 = box
    return img[max(0, int(y0 * H)):min(H, int(y1 * H)), max(0, int(x0 * W)):min(W, int(x1 * W))]


def isolate_line(crop):
    """Keep only the dominant line of text in a crop, dropping slivers of neighbouring lines."""
    h = crop.shape[0]
    if h < 12:
        return crop
    gray = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    k = max(31, int(h * 0.9)) // 2 * 2 + 1
    ink = (cv2.medianBlur(gray, k).astype(int) - gray.astype(int)) > 25     # darker than the paper
    prof = ink.mean(axis=1)
    if prof.max() < 0.02:
        return crop
    on = prof > 0.25 * prof.max()
    runs, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append([start, i])
            start = None
    if start is not None:
        runs.append([start, h])
    merged = [runs[0]]
    for a, b in runs[1:]:
        if a - merged[-1][1] <= max(2, 0.12 * h):
            merged[-1][1] = b
        else:
            merged.append([a, b])
    a, b = max(merged, key=lambda r: prof[r[0]:r[1]].sum())
    pad = max(2, int(0.2 * (b - a)))
    return crop[max(0, a - pad):min(h, b + pad)]


def drop_small_prefix(crop):
    """Cut off a small-print label ('Fille de', 'Adresse', 'a') standing before a value printed
    in taller capitals: a column belongs to the value when its ink is nearly as tall as the
    tallest letters of the crop. Everything left of the first such stretch is dropped."""
    h = crop.shape[0]
    gray = cv2.GaussianBlur(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    k = max(31, int(h * 0.9)) // 2 * 2 + 1
    ink = (cv2.medianBlur(gray, k).astype(int) - gray.astype(int)) > 25
    has = ink.any(axis=0)
    if has.sum() < 10:
        return crop
    top = np.where(has, ink.argmax(axis=0), 0)
    bottom = np.where(has, h - 1 - ink[::-1].argmax(axis=0), 0)
    extent = np.where(has, bottom - top + 1, 0)
    tall = extent >= 0.82 * np.percentile(extent[has], 90)
    for i in range(len(tall) - 3):
        if tall[i:i + 4].all():
            return crop[:, max(0, i - 3):]
    return crop


TARGET_HEIGHT = {"rapidocr": 40.0}          # text height each engine likes; default 90 (Tesseract)


def prep_crop(crop, target=90.0):
    """Resize a text crop so its height is about `target` pixels and add a margin around the text.
    PP-OCR (RapidOCR) wants small text: enlarged as much as for Tesseract it splits a line into
    overlapping fragments."""
    scale = min(6.0, max(0.3, target / max(crop.shape[0], 1)))
    big = cv2.resize(crop, None, fx=scale, fy=scale,
                     interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    return cv2.copyMakeBorder(big, 15, 15, 15, 15, cv2.BORDER_REPLICATE)


def region_crop(img, box, kind):
    """The tight crop of one field (None if the box is empty). Used by every engine and the fallback."""
    crop = crop_box(img, box)
    if crop.size == 0:
        return None
    crop = isolate_line(crop)
    if kind in ("name", "parent", "place", "text"):
        crop = drop_small_prefix(crop)
    return crop


def ocr_region(img, box, kind, engine):
    """(raw text, confidence) read from one box of the card."""
    crop = region_crop(img, box, kind)
    if crop is None:
        return "", 0.0
    items = sorted(ENGINES[engine](prep_crop(crop, TARGET_HEIGHT.get(engine, 90.0)), kind=kind),
                   key=lambda i: i["x0"])
    if not items:
        return "", 0.0
    return " ".join(i["text"] for i in items), float(np.mean([i["conf"] for i in items]))


# ================================================================ helpers
def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.upper()).strip()


def similarity(a, b) -> float:
    return difflib.SequenceMatcher(None, norm(str(a)), norm(str(b))).ratio()


def field(value, conf, source, flags=None):
    return {"value": value, "conf": round(float(conf), 2), "source": source, "flags": flags or []}


DIGIT_FIX = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "T": "7"}
LETTER_FIX = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}


def to_digits(s):
    return "".join(DIGIT_FIX.get(c, c) for c in s.upper())


def to_letters(s):
    return "".join(LETTER_FIX.get(c, c) for c in s.upper())


# ================================================================ cleaning by kind
def clean_name(text, strip_labels=False):
    t = re.sub(r"[^A-Z' \-]", " ", norm(text.replace("’", "'")))
    if strip_labels:      # "Fille de", "Fils de", "Et de" and the garbled forms the OCR makes of them
        t = re.sub(r"^(?:[A-Z]{1,5}\s+)?[A-Z]{0,4}DE\s+(?=\S)", "", t.strip())
    toks = t.split()
    while len(toks) > 1 and len(toks[0]) == 1:          # stray single characters at the edges
        toks.pop(0)
    while len(toks) > 1 and len(toks[-1]) == 1:
        toks.pop()
    return " ".join(toks)


def clean_place(text):
    return clean_name(text, strip_labels=False)


def clean_text(text):
    t = re.sub(r"[^A-Z0-9' /.,\-]", " ", norm(text.replace("’", "'")))
    t = re.sub(r"^ADRESSE\s*", "", t.strip())
    toks = t.split()
    if len(toks) > 2 and similarity(toks[0], "ADRESSE") >= 0.7:      # garbled "Adresse" label
        toks.pop(0)
    while len(toks) > 1 and len(toks[0]) == 1 and not toks[0].isdigit():
        toks.pop(0)
    return " ".join(toks)


def clean_date(text):
    t = to_digits(text.replace(" ", ""))
    m = re.search(r"(\d{2})[/.\-]?(\d{2})[/.\-]?(\d{4})", t)
    if not m:
        return None
    try:
        d, mo, y = (int(g) for g in m.groups())
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def clean_cin(text):
    t = re.sub(r"[^A-Z0-9]", "", text.upper())
    if re.fullmatch(r"[A-Z]{1,2}[0-9]{5,7}", t):
        return t
    m = re.search(r"[A-Z]{1,2}[0-9]{5,7}", t)
    if m:
        return m.group(0)
    for p in (1, 2):
        cand = to_letters(t[:p]) + to_digits(t[p:])
        if re.fullmatch(r"[A-Z]{1,2}[0-9]{5,7}", cand):
            return cand
    return None


def clean_number(text):
    t = re.sub(r"[^A-Z0-9]", "", text.upper())
    return t if len(t) >= 6 else None


def clean_sex(text):
    t = re.sub(r"[^A-Z]", "", text.upper())
    return t[0] if t and t[0] in "MF" else None


def clean_civil(text):
    m = re.search(r"\d{3,5}\s?/\s?\d{3,5}\s?/\s?\d{4}", to_digits(text))
    if m:
        return re.sub(r"\s", "", m.group(0)), []
    t = re.sub(r"[^A-Z0-9/ ]", "", text.upper()).strip()
    return (t or None), (["unusual format"] if t else [])


def clean_value(kind, text):
    """(value, flags) for the raw text of one box; value None if nothing usable was read."""
    if kind == "name":
        v = clean_name(text)
    elif kind == "parent":
        v = clean_name(text, strip_labels=True)
    elif kind == "place":
        v = clean_place(text)
    elif kind == "text":
        v = clean_text(text)
    elif kind == "date":
        v = clean_date(text)
    elif kind == "cin":
        v = clean_cin(text)
    elif kind == "number":
        v = clean_number(text)
    elif kind == "sex":
        v = clean_sex(text)
    elif kind == "civil":
        return clean_civil(text)
    else:
        v = text.strip()
    return (v or None), []


FALLBACK_CONF = 0.60                 # below this (or empty / flagged) a field goes to the vision fallback
FALLBACK_KINDS = {"name", "parent", "place", "text", "date", "cin", "number", "civil"}


def plausible(kind, value):
    """Sanity limits for a value that came from the fallback (it is also checked by clean_value)."""
    if kind == "date":
        return 1900 <= int(value[:4]) <= 2100
    if kind in ("name", "parent", "place"):
        return len(value) >= 2
    return bool(value)


def fallback_field(fb, img, spec, current):
    """Ask the vision fallback about this one crop. Returns a field, or None if it did not help."""
    kind = spec["kind"]
    crop = region_crop(img, spec["box"], kind)
    text = fb.read(prep_crop(crop), kind) if crop is not None else None
    if not text:
        return None
    value, flags = clean_value(kind, text)
    if not value or flags or not plausible(kind, value):
        return None
    note = "read by the Gemini vision fallback: please check"
    if current and current["value"] and norm(str(current["value"])) != norm(str(value)):
        note += f" (OCR read {current['value']!r})"
    f = field(value, 0.75, "gemini_vision", [note])
    f["engine"] = "gemini_vision"
    return f


def read_fields(img, engine, boxes, fallback=None):
    """Read every non-MRZ box. Returns (fields, raw) where raw keeps the text as the OCR gave it.
    With several engines the better valid reading wins and agreement raises the confidence."""
    fields, raw = {}, {}
    names = engine_names(engine)
    for key, spec in boxes.items():
        if spec["kind"] == "mrz":
            continue
        cands = []
        for name in names:
            text, conf = ocr_region(img, spec["box"], spec["kind"], name)
            value, flags = clean_value(spec["kind"], text)
            cands.append({"engine": name, "text": text, "conf": conf, "value": value, "flags": flags})
        got = [c for c in cands if c["value"]]
        best = max(got, key=lambda c: (not c["flags"], c["conf"])) if got else max(cands, key=lambda c: c["conf"])
        raw[key] = {"box": spec["box"], "text": best["text"], "conf": round(best["conf"], 2),
                    "engine": best["engine"]}
        if len(cands) > 1:
            raw[key]["alternatives"] = {c["engine"]: c["text"] for c in cands if c is not best}
        current = None
        if best["value"]:
            agree = sum(norm(str(c["value"])) == norm(str(best["value"])) for c in got)
            conf = min(1.0, best["conf"] + 0.1 * (agree - 1))
            current = field(best["value"], conf, "region", best["flags"])
            current["engine"] = best["engine"]
        weak = current is None or current["conf"] < FALLBACK_CONF or current["flags"]
        if weak and fallback is not None and fallback.can("field") and spec["kind"] in FALLBACK_KINDS:
            alt = fallback_field(fallback, img, spec, current)
            if alt:
                raw[key]["fallback"] = alt["value"]
                current = alt
        if current:
            fields[key] = current
    return fields, raw


# ================================================================ MRZ
def mrz_value(c: str) -> int:
    if c.isdigit():
        return int(c)
    if "A" <= c <= "Z":
        return ord(c) - 55
    return 0


def mrz_check(s: str) -> int:
    w = [7, 3, 1]
    return sum(mrz_value(c) * w[i % 3] for i, c in enumerate(s)) % 10


def clean_mrz_line(t: str) -> str:
    t = t.upper().replace(" ", "")
    for ch in "«‹〈(){}[]":
        t = t.replace(ch, "<")
    return re.sub(r"[^A-Z0-9<]", "", t)


def fix_chars(s: str, kind: str) -> str:
    table = DIGIT_FIX if kind == "d" else LETTER_FIX
    return "".join(table.get(c, c) for c in s)


def fit_line2(l: str) -> str:
    """Line 2 must be 30 characters ending in a check digit. If the OCR added or dropped
    filler characters, repair the filler zone and keep the final digit."""
    if len(l) == 30:
        return l
    if len(l) >= 20 and l[-1].isdigit():
        return l[:18] + (l[18:-1] + "<" * 11)[:11] + l[-1]
    return (l + "<" * 30)[:30]


def fit_line1(l: str) -> str:
    """Line 1 is 30 characters; the document number (positions 5-13) has a check digit at 14.
    If the OCR inserted or dropped one character there, find the single edit that satisfies it."""
    if len(l) in (29, 31):
        fixes = []
        for i in range(5, 14):
            cand = l[:i] + l[i + 1:] if len(l) == 31 else l[:i] + "<" + l[i:]
            if len(cand) == 30 and check_ok(cand[5:14], cand[14]):
                fixes.append(cand)
        if len(fixes) >= 1:
            return fixes[0]
    return l


def repair_line3(t: str) -> str:
    """Line 3 is SURNAME<<GIVEN<<<<<... The OCR often turns a filler '<' into a letter (K, C, X, L)
    or adds a stray letter inside / at the end of the filler run. Clean that up."""
    t = t.rstrip("<")
    if "<<" not in t:                                   # separator broken: 'JADIB<K<FAKHREDDINE'
        t = re.sub(r"(?<=[A-Z])<+[KCXL]<+(?=[A-Z])", "<<", t)
    t = re.sub(r"(?<=[A-Z])<[KCXL](?=<<)", "", t)         # 'JADIB<K<<FAKH...' -> 'JADIB<<FAKH...'
    t = re.sub(r"(?<=<<)[A-Z](?=<<|$)", "", t)          # lone letter inside / at the end of the filler
    return t


def fix_mrz(l1: str, l2: str, l3: str):
    l3 = repair_line3(l3)
    l1 = fit_line1(l1)
    if len(l1) >= 2 and l1[1] in "KXCL":
        l1 = l1[0] + "<" + l1[2:]
    l2 = fit_line2(l2)
    l1, l2, l3 = [(l + "<" * 30)[:30] for l in (l1, l2, l3)]
    l1 = fix_chars(l1[:5], "a") + l1[5:14] + fix_chars(l1[14], "d") + l1[15:]
    l2 = (fix_chars(l2[:7], "d") + fix_chars(l2[7], "a") + fix_chars(l2[8:15], "d")
          + fix_chars(l2[15:18], "a") + l2[18:29] + fix_chars(l2[29], "d"))
    l3 = fix_chars(l3, "a")
    return l1, l2, l3


def mrz_date(yymmdd: str, birth: bool):
    try:
        yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
        year = (1900 + yy if yy > date.today().year % 100 else 2000 + yy) if birth else 2000 + yy
        return date(year, mm, dd).isoformat()
    except ValueError:
        return None


def check_ok(data: str, digit: str) -> bool:
    return digit.isdigit() and mrz_check(data) == int(digit)


CONFUSE = {"0": "O", "O": "0", "1": "I", "I": "1", "2": "Z", "Z": "2",
           "5": "S", "S": "5", "8": "B", "B": "8", "6": "G", "G": "6"}


def repair_with_check(data: str, ok) -> str:
    """Undo look-alike confusions (O/0, I/1, ...) if exactly one fix satisfies the check."""
    if ok(data):
        return data
    amb = [i for i, c in enumerate(data) if c in CONFUSE]
    for n in (1, 2):
        found = []
        for idx in combinations(amb, n):
            cand = list(data)
            for i in idx:
                cand[i] = CONFUSE[cand[i]]
            cand = "".join(cand)
            if ok(cand):
                found.append(cand)
        if found:
            return found[0] if len(found) == 1 else data
    return data


def parse_mrz(lines, ocr_conf):
    l1, l2, l3 = fix_mrz(*lines)
    doc = repair_with_check(l1[5:14], lambda d: check_ok(d, l1[14]))
    l1 = l1[:5] + doc + l1[14:]

    def composite_ok(opt, zone=None):
        zone = l2[18:29] if zone is None else zone
        return check_ok(l1[5:15] + opt + l2[0:7] + l2[8:15] + zone, l2[29])
    if l2[18:29] != "<" * 11:       # (the letter K is worth 20, so it can slip past the check)
        for zone in ("<" * 11, re.sub(r"[KCXL]", "<", l2[18:29])):
            if composite_ok(l1[15:30], zone):
                l2 = l2[:18] + zone + l2[29:]
                break
    l1 = l1[:15] + repair_with_check(l1[15:30], composite_ok)
    checks = {
        "card_number": check_ok(l1[5:14], l1[14]),
        "birth_date": check_ok(l2[0:6], l2[6]),
        "expiry_date": check_ok(l2[8:14], l2[14]),
        "all": check_ok(l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29], l2[29]),
    }
    parts = [p for p in l3.split("<<") if p]
    last = parts[0].replace("<", " ").strip() if parts else ""
    first = " ".join(parts[1:]).replace("<", " ").strip()

    def f(value, key):
        ok = checks.get(key, checks["all"])
        return field(value, ocr_conf * (1.0 if ok else 0.5), "mrz",
                     [] if ok else ["mrz check digit failed"])

    sex = l2[7] if l2[7] in "MF" else None
    return {
        "mrz": {"line1": l1, "line2": l2, "line3": l3, "checks": checks},
        "last_name": f(last, "all"), "first_name": f(first, "all"),
        "birth_date": f(mrz_date(l2[0:6], True), "birth_date"),
        "expiry_date": f(mrz_date(l2[8:14], False), "expiry_date"),
        "sex": f(sex, "all"),
        "card_number": f(l1[5:14].strip("<"), "card_number"),
        "cin_number": f((re.search(r"[A-Z]{1,2}[0-9]{5,7}", l1[15:30]) or [l1[15:30].strip("<")])[0], "all"),
    }


def mrz_from_boxes(img, engine, boxes):
    """Read the three MRZ lines from their own boxes (engine: one engine name)."""
    lines, confs = [], []
    for i in (1, 2, 3):
        spec = boxes.get(f"mrz_line{i}")
        if not spec:
            return None
        text, conf = ocr_region(img, spec["box"], "mrz", engine)
        lines.append(clean_mrz_line(text))
        confs.append(conf)
    if min(len(l) for l in lines) < 15:
        return None
    return parse_mrz(lines, float(np.mean(confs)))


def mrz_from_block(img, engine):
    """Fallback: read the whole bottom block and pick out the three longest-looking rows."""
    h = img.shape[0]
    gray = cv2.cvtColor(img[int(0.58 * h):], cv2.COLOR_BGR2GRAY)
    big = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    big = cv2.cvtColor(cv2.createCLAHE(2.0, (8, 8)).apply(big), cv2.COLOR_GRAY2BGR)
    rows = to_rows(ENGINES[engine](big, kind="mrz_block"), big.shape[0], tol=0.07)
    cand = [(clean_mrz_line(r["text"]), r["conf"]) for r in rows]
    cand = [(t, c) for t, c in cand if len(t) >= 22][-3:]
    if len(cand) < 3:
        return None
    return parse_mrz([t for t, _ in cand], float(np.mean([c for _, c in cand])))


def _mrz_score(m):
    c = m["mrz"]["checks"]
    return (bool(c["all"]), sum(bool(v) for v in c.values()))


def mrz_from_fallback(img, boxes, fallback):
    """Ask the vision fallback to transcribe the three MRZ line crops; the check digits decide."""
    lines = []
    for i in (1, 2, 3):
        spec = boxes.get(f"mrz_line{i}")
        crop = region_crop(img, spec["box"], "mrz") if spec else None
        text = fallback.read(prep_crop(crop), "mrz") if crop is not None else None
        line = clean_mrz_line(text or "")
        if len(line) < 20:
            return None
        lines.append(line)
    m = parse_mrz(lines, 0.75)
    m["mrz"]["fallback"] = True
    return m


def best_mrz(img, engine, boxes, fallback=None):
    """Use the box reading of each engine (and the block reading if the check digits do not all pass);
    keep the reading with the most valid check digits. If none is fully valid, the vision fallback may
    transcribe the lines, and its result is used only if the check digits improve."""
    def good(m):
        c = m["mrz"]["checks"]
        return c["all"] and c["birth_date"] and c["expiry_date"]
    cands = []
    for name in engine_names(engine):
        a = mrz_from_boxes(img, name, boxes)
        if a:
            cands.append(a)
        if a and good(a):
            break
        b = mrz_from_block(img, name)
        if b:
            cands.append(b)
        if b and good(b):
            break
    best = max(cands, key=_mrz_score) if cands else None
    if (best is None or not good(best)) and fallback is not None and fallback.can("mrz"):
        fb = mrz_from_fallback(img, boxes, fallback)
        if fb and (best is None or _mrz_score(fb) > _mrz_score(best)):
            best = fb
    return best


# ================================================================ reconcile two readings
def reconcile(primary: dict, mrz: dict) -> dict:
    """Combine the box reading with the MRZ reading of the same field.

    Agreement raises the confidence. On disagreement the MRZ wins if its check digit passed."""
    out = dict(primary)
    for key, m in mrz.items():
        p = primary.get(key)
        if not p:
            out[key] = m
        elif norm(str(p["value"])) == norm(str(m["value"])):
            out[key] = field(m["value"], min(1.0, max(p["conf"], m["conf"]) + 0.15), "region+mrz")
        elif not m["flags"]:
            out[key] = field(m["value"], m["conf"], "mrz",
                             [f"box read {p['value']!r}, corrected from the MRZ"])
        else:
            out[key] = field(p["value"], p["conf"] * 0.6, p["source"],
                             [f"box read {p['value']!r} but MRZ says {m['value']!r} (MRZ check failed)"])
    return out


def read_front(img, engine, layout, fallback=None):
    fields, raw = read_fields(img, engine, layout["front"], fallback)
    return {"side": "front", "fields": fields, "regions": raw, "flags": []}


def _read_back_once(img, engine, layout, fallback=None):
    out = {"side": "back", "flags": []}
    fields, raw = read_fields(img, engine, layout["back"], fallback)
    out["regions"] = raw
    mrz = best_mrz(img, engine, layout["back"], fallback)
    if mrz:
        out["mrz"] = mrz.pop("mrz")
        fields = reconcile(fields, mrz)
    else:
        out["flags"].append("MRZ not found")
    out["fields"] = fields
    return out


def _back_score(r):
    checks = r.get("mrz", {}).get("checks", {})
    return (sum(bool(v) for v in checks.values()), len(r["fields"]))


def read_back(img, engine, layout, fallback=None):
    """Read the back; if its MRZ does not fully check out, the card may be upside down: try 180 degrees.
    (The vision fallback is only used on the straight reading, so an upside-down card costs no extra calls.)"""
    out = _read_back_once(img, engine, layout, fallback)
    if _back_score(out)[0] < 4:
        turned = _read_back_once(cv2.rotate(img, cv2.ROTATE_180), engine, layout)
        if _back_score(turned) > _back_score(out):
            turned["flags"].append("card was upside down: read after a 180 degree turn")
            return turned
    return out


def crosscheck_with_mrz(results):
    """Check the front against the back's MRZ (all photos are assumed to show the same card)."""
    ref = None
    for r in results:
        if r["side"] == "back" and "mrz" in r:
            q = (r["mrz"]["checks"]["all"], r["fields"].get("last_name", {}).get("conf", 0))
            if ref is None or q > ref[0]:
                ref = (q, r)
    for r in results:
        if r["side"] != "front":
            continue
        if ref is None:
            r["flags"].append("not checked against the MRZ (no MRZ was read)")
            continue
        ref_fields = ref[1]["fields"]
        f = r["fields"]
        last, first = f.get("last_name"), f.get("first_name")
        m_last, m_first = ref_fields.get("last_name"), ref_fields.get("first_name")
        if last and first and m_last and m_first:
            as_is = similarity(last["value"], m_last["value"]) + similarity(first["value"], m_first["value"])
            swapped = similarity(last["value"], m_first["value"]) + similarity(first["value"], m_last["value"])
            if swapped > as_is and swapped / 2 >= 0.6:
                f["last_name"], f["first_name"] = (
                    field(first["value"], first["conf"], "region", ["swapped: matches MRZ surname/given name"]),
                    field(last["value"], last["conf"], "region", ["swapped: matches MRZ surname/given name"]))
                r["flags"].append("the card prints the first name in the 'last_name' box: fix your layout")
            elif as_is / 2 < 0.5:
                r["flags"].append("names do not resemble the MRZ names")
        for key in ("last_name", "first_name"):          # same name, small spelling slips: trust the MRZ
            mine, theirs = f.get(key), ref_fields.get(key)
            if mine and theirs and mine["value"] != theirs["value"] and 0.75 <= similarity(mine["value"], theirs["value"]):
                f[key] = field(theirs["value"], theirs["conf"], "mrz",
                               [f"box read {mine['value']!r}, spelling taken from the MRZ"])
        shared = {k: ref_fields[k] for k in ("birth_date", "expiry_date", "cin_number") if k in ref_fields}
        r["fields"] = reconcile(r["fields"], shared)


def merge_sides(*results):
    """One value per field from the front and back readings.
    Prefer values without warning flags, never prefer an MRZ value whose check digit failed over a box
    reading, then take the higher confidence."""
    def rank(f):
        return (not f.get("flags"), not (f["source"] == "mrz" and f.get("flags")), f["conf"])
    merged = {}
    for res in results:
        for k, v in res["fields"].items():
            if k not in merged or rank(v) > rank(merged[k]):
                merged[k] = v
    return merged


# ================================================================ evaluation
def is_placeholder(v) -> bool:
    return not isinstance(v, str) or not v.strip() or v.startswith(("e.g.", "YYYY", "F or M", "("))


def iso_date(v):
    """25-12-2001 or 25/12/2001 -> 2001-12-25 (the OCR reports ISO dates). Other values are unchanged."""
    m = re.fullmatch(r"\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\s*", str(v))
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else v


def score(results, gt):
    """Per-field statistics against the ground truth: ({(side, field): {n, exact, sim}}, misses)."""
    stats, misses = {}, []
    for r in results:
        side = r["side"]
        for key, spec in gt.get(side, {}).items():
            if key.startswith("_") or key == "mrz" or is_placeholder(spec):
                continue
            got = r["fields"].get(key, {}).get("value")
            if key.endswith("_date"):
                spec = iso_date(spec)
            a, b = norm(str(spec)), norm(str(got or ""))
            s = stats.setdefault((side, key), {"n": 0, "exact": 0, "sim": 0.0})
            s["n"] += 1
            s["exact"] += int(a == b)
            s["sim"] += difflib.SequenceMatcher(None, a, b).ratio()
            if a != b:
                misses.append(f"  {r['file']:<28}{key:<22}expected {spec!r}, got {got!r}")
        mrz_gt = gt.get(side, {}).get("mrz", {})
        for i in (1, 2, 3):
            spec = mrz_gt.get(f"line{i}")
            if is_placeholder(spec) or "mrz" not in r:
                continue
            a, b = spec.replace(" ", "").upper(), r["mrz"][f"line{i}"]
            s = stats.setdefault((side, f"mrz_line{i}"), {"n": 0, "exact": 0, "sim": 0.0})
            s["n"] += 1
            s["exact"] += int(a == b)
            s["sim"] += difflib.SequenceMatcher(None, a, b).ratio()
    return stats, misses


def evaluate(results, gt, max_errors=15):
    stats, misses = score(results, gt)
    print(f"\n{'field':<28}{'photos':>7}{'exact':>9}{'similarity':>12}")
    for (side, key), s in sorted(stats.items()):
        print(f"{side + '.' + key:<28}{s['n']:>7}{s['exact'] / s['n']:>9.0%}{s['sim'] / s['n']:>12.2f}")
    if not stats:
        print("(no filled-in ground truth fields to compare against)")
    if misses:
        Path("data/ocr").mkdir(parents=True, exist_ok=True)
        Path("data/ocr/errors.txt").write_text("\n".join(misses), encoding="utf-8")
        shown = misses if max_errors == 0 else misses[:max_errors]
        print(f"\nWhat went wrong (first {len(shown)} of {len(misses)}; all saved in data/ocr/errors.txt):")
        print("\n".join(shown))


def names_report(results, gt=None):
    """Print what each source says about the last/first name, to see where a swap comes from."""
    print("\nNAMES CHECK")
    mrz_names = None
    for r in results:
        if r["side"] == "back" and "mrz" in r:
            last, first = r["fields"].get("last_name"), r["fields"].get("first_name")
            if last and first:
                print(f"  {r['file']}: MRZ line 3 = {r['mrz']['line3']!r}  ->  last={last['value']!r}, first={first['value']!r}")
                if mrz_names is None or r["mrz"]["checks"]["all"]:
                    mrz_names = (last["value"], first["value"])
    for r in results:
        if r["side"] == "front":
            raw = r.get("regions", {})
            f = r["fields"]
            print(f"  {r['file']}: last-name box read {raw.get('last_name', {}).get('text')!r}, "
                  f"first-name box read {raw.get('first_name', {}).get('text')!r}  ->  "
                  f"last={f.get('last_name', {}).get('value')!r}, first={f.get('first_name', {}).get('value')!r}")
    g = (gt or {}).get("front", {})
    g_last, g_first = g.get("last_name"), g.get("first_name")
    if gt and not is_placeholder(g_last) and not is_placeholder(g_first):
        print(f"  ground truth: last={g_last!r}, first={g_first!r}")
        if mrz_names:
            same = similarity(g_last, mrz_names[0]) + similarity(g_first, mrz_names[1])
            flipped = similarity(g_last, mrz_names[1]) + similarity(g_first, mrz_names[0])
            if flipped > same and flipped / 2 >= 0.6:
                print("  >>> Your ground_truth.json has last_name and first_name the OTHER WAY ROUND "
                      "compared with the MRZ (the MRZ is SURNAME<<GIVEN NAME).")
            elif same / 2 >= 0.6:
                print("  ground truth agrees with the MRZ roles.")
    if not mrz_names:
        print("  (no MRZ was read, so the roles could not be checked)")


# ================================================================ drawing
def draw_boxes(img, boxes, raw=None):
    """Draw every field box (and, if given, the text read in it) on a copy of the card."""
    dbg = img.copy()
    H, W = dbg.shape[:2]
    for key, spec in boxes.items():
        x0, y0, x1, y1 = spec["box"]
        p0, p1 = (int(x0 * W), int(y0 * H)), (int(x1 * W), int(y1 * H))
        cv2.rectangle(dbg, p0, p1, (0, 160, 0), 2)
        label = key if raw is None else f"{key}: {raw.get(key, {}).get('text', '')[:28]}"
        cv2.putText(dbg, label, (p0[0] + 2, max(12, p0[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.42, (0, 0, 255), 1, cv2.LINE_AA)
    return dbg


def list_cards(src: Path, side: str):
    folder = src / side
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in EXTS) if folder.exists() else []


# ================================================================ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", default="data/warped")
    ap.add_argument("--out", default="data/ocr")
    ap.add_argument("--gt", default=None, help="ground_truth.json to score against")
    ap.add_argument("--engine", choices=list(ENGINES) + ["ensemble"], default="tesseract",
                    help="tesseract (default), rapidocr, paddle, or ensemble = rapidocr + tesseract")
    ap.add_argument("--gemini-fallback", action="store_true",
                    help="send single low-confidence field crops to Gemini vision (needs GEMINI_API_KEY)")
    ap.add_argument("--layout", default=None, help="field map file (default: layout.json if present)")
    ap.add_argument("--show-layout", action="store_true", help="draw the boxes on your cards and stop")
    ap.add_argument("--write-layout", action="store_true", help="save the built-in map as layout.json")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--errors", type=int, default=15, help="how many mistakes to print (0 = all)")
    args = ap.parse_args()
    print(VERSION)

    if args.write_layout:
        LAYOUT_FILE.write_text(json.dumps(LAYOUT, indent=2), encoding="utf-8")
        print(f"Wrote {LAYOUT_FILE}. Edit the boxes, or run tools/calibrate_layout.py to draw them.")
        return
    layout = load_layout(args.layout)
    src, out_dir = Path(args.src), Path(args.out)

    if args.show_layout:
        for side in ("front", "back"):
            out = Path("data/layout_debug") / side
            out.mkdir(parents=True, exist_ok=True)
            for p in list_cards(src, side):
                cv2.imwrite(str(out / p.name), draw_boxes(cv2.imread(str(p)), layout[side]))
            print(f"{side}: {len(list_cards(src, side))} cards drawn in {out}")
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    fallback = None
    if args.gemini_fallback:
        from identity import ocr_fallback
        fallback = ocr_fallback.Fallback()
        if not fallback.key:
            print("--gemini-fallback needs GEMINI_API_KEY: running without it.")
            fallback = None
    results = []
    for side, reader in (("front", read_front), ("back", read_back)):
        if not (src / side).exists():
            print(f"(missing folder: {src / side})")
            continue
        for p in list_cards(src, side):
            img = cv2.imread(str(p))
            if img is None:
                continue
            if fallback:
                fallback.calls = 0                      # the cap applies per card side
            res = reader(img, args.engine, layout, fallback)
            res["file"] = f"{side}/{p.name}"
            results.append(res)
            print(f"{res['file']:<28}{len(res['fields'])} fields read  {' '.join(res['flags'])}")
            if args.debug:
                dbg_dir = Path("data/ocr_debug") / side
                dbg_dir.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(dbg_dir / p.name), draw_boxes(img, layout[side], res["regions"]))

    crosscheck_with_mrz(results)
    (out_dir / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    print(f"\nSaved {out_dir / 'results.json'}")
    gt = json.loads(Path(args.gt).read_text(encoding="utf-8")) if args.gt else None
    names_report(results, gt)
    if gt:
        evaluate(results, gt, args.errors)


if __name__ == "__main__":
    main()