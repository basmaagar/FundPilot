"""Detect a CIN in a photo, warp it flat, and check image quality.

Usage:
    python -m identity.card_detect                      # data/raw -> data/warped
    python -m identity.card_detect --in data/raw --out data/warped

Input layout:  data/raw/front/*.jpg and data/raw/back/*.jpg
Output:        data/warped/front|back/   flat cropped cards
               data/debug/front|back/    original photo with the detected outline
                                         (green = accepted, red = rejected as not found)

How detection works:
  1. Find long straight lines in the photo (Hough transform).
  2. Combine them into every plausible 4-sided shape with a card-like ratio.
  3. Score each shape by how strongly its four sides follow real edges with a
     consistent light/dark direction. Textured backgrounds (fabric, wood) fail
     this test because their edges point in random directions.
  4. Keep the best shape.
"""
import argparse
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np

CARD_W, CARD_H = 1000, 630          # ID-1 ratio is about 1.586
CARD_RATIO = 1.586
RATIO_TOL = 0.50                    # accepted deviation of the shape's ratio (perspective bends it)
BLUR_MIN = 100.0                    # variance of Laplacian; below = too blurry
GLARE_MAX = 0.04                    # fraction of near-white pixels; above = glare
MIN_AREA_RATIO = 0.08               # card must cover at least 8% of the photo
MAX_AREA_RATIO = 0.97               # more than this = the photo frame, not the card
MIN_SCORE = 0.30                    # below this, report "card not found"
WORK_SIZE = 800                     # longest side used for detection
EXTS = {".jpg", ".jpeg", ".png", ".webp"}


# ---------------------------------------------------------------- geometry
def order_points(pts: np.ndarray) -> np.ndarray:
    """Return points as top-left, top-right, bottom-right, bottom-left."""
    pts = pts.reshape(4, 2).astype("float32")
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)],
                     pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def quad_ratio(quad: np.ndarray) -> float:
    r = order_points(quad)
    w = (np.linalg.norm(r[1] - r[0]) + np.linalg.norm(r[2] - r[3])) / 2
    h = (np.linalg.norm(r[3] - r[0]) + np.linalg.norm(r[2] - r[1])) / 2
    return max(w, h) / max(1.0, min(w, h))


def interior_angles_ok(q: np.ndarray, lo=55, hi=125) -> bool:
    for i in range(4):
        a, b, c = q[i - 1], q[i], q[(i + 1) % 4]
        v1, v2 = a - b, c - b
        cosang = v1 @ v2 / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-9)
        ang = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
        if not lo <= ang <= hi:
            return False
    return True


def is_convex(q: np.ndarray) -> bool:
    signs = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        signs.append(np.sign((b - a)[0] * (c - b)[1] - (b - a)[1] * (c - b)[0]))
    return all(s == signs[0] for s in signs) and signs[0] != 0


def geometry_factor(q: np.ndarray, shape) -> float:
    """0 if the shape cannot be a card, otherwise a factor in (0, 1]."""
    h, w = shape[:2]
    if not is_convex(q) or not interior_angles_ok(q):
        return 0.0
    ratio = cv2.contourArea(q.astype("float32")) / float(h * w)
    if ratio < MIN_AREA_RATIO or ratio > MAX_AREA_RATIO:
        return 0.0
    dev = abs(quad_ratio(q) - CARD_RATIO)
    if dev > RATIO_TOL:
        return 0.0
    xs, ys = q[:, 0], q[:, 1]
    m = 3
    touches = sum([xs.min() < m, ys.min() < m, xs.max() > w - m, ys.max() > h - m])
    frame_penalty = 0.4 if touches >= 3 else 1.0
    return float(ratio ** 0.5 * (1 - 0.3 * dev / RATIO_TOL) * frame_penalty)


# ---------------------------------------------------------------- edge support
def gradients(gray: np.ndarray):
    g = cv2.GaussianBlur(gray, (5, 5), 0)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    return gx, gy


def side_support(a, b, centre, gx, gy, n=60, reach=3, tref=10.0) -> float:
    """How strongly the segment a-b follows an edge with a consistent direction."""
    t = b - a
    length = np.linalg.norm(t)
    if length < 5:
        return 0.0
    t = t / length
    nrm = np.array([-t[1], t[0]])
    if (centre - (a + b) / 2) @ nrm < 0:
        nrm = -nrm                                  # make the normal point inward
    pts = a[None] + (b - a)[None] * np.linspace(0.05, 0.95, n)[:, None]
    h, w = gx.shape
    best = np.zeros(n)
    for k in range(-reach, reach + 1):
        q = pts + k * nrm
        xi = np.clip(np.round(q[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(q[:, 1]).astype(int), 0, h - 1)
        v = gx[yi, xi] * nrm[0] + gy[yi, xi] * nrm[1]   # gradient across the side
        better = np.abs(v) > np.abs(best)
        best[better] = v[better]
    pos = np.clip(best / tref, 0, 1).mean()         # card lighter than background
    neg = np.clip(-best / tref, 0, 1).mean()        # card darker than background
    return float(max(pos, neg))


def edge_support(q: np.ndarray, gx, gy) -> float:
    centre = q.mean(axis=0)
    sides = [side_support(q[i], q[(i + 1) % 4], centre, gx, gy) for i in range(4)]
    return float(0.5 * np.mean(sides) + 0.5 * min(sides))   # every side must follow an edge


def score_quad(q: np.ndarray, shape, gx, gy) -> float:
    g = geometry_factor(q, shape)
    if g == 0:
        return 0.0
    return g * edge_support(q, gx, gy)


# ---------------------------------------------------------------- candidates
def _angdiff(a, b):
    d = abs(a - b)
    return min(d, np.pi - d)


def detect_lines(gray: np.ndarray, gx, gy, keep=40):
    """Long straight lines as (theta, rho, weight); normal form x*cos+y*sin=rho.

    Each line is ranked by length x how consistently it separates light from dark,
    so card borders beat text rows and fabric texture."""
    g = cv2.GaussianBlur(gray, (5, 5), 0)
    med = float(np.median(g))
    edges = cv2.Canny(g, int(max(0, 0.66 * med)), int(min(255, 1.33 * med)))
    edges |= cv2.Canny(g, 20, 60)
    side = max(gray.shape)
    segs = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=40,
                           minLineLength=int(0.10 * side), maxLineGap=int(0.03 * side))
    if segs is None:
        return []
    segs = sorted(segs.reshape(-1, 4), key=lambda s: -np.hypot(s[2] - s[0], s[3] - s[1]))

    lines = []      # [theta, rho, total length, endpoints...]
    for x1, y1, x2, y2 in segs:
        p1, p2 = np.array([x1, y1], float), np.array([x2, y2], float)
        d = p2 - p1
        length = np.linalg.norm(d)
        th = (np.arctan2(d[1], d[0]) + np.pi / 2) % np.pi
        n = np.array([np.cos(th), np.sin(th)])
        rho = float(p1 @ n)
        mid = (p1 + p2) / 2
        for ln in lines:
            nl = np.array([np.cos(ln[0]), np.sin(ln[0])])
            if _angdiff(th, ln[0]) < np.radians(3) and abs(mid @ nl - ln[1]) < 10:
                ln[2] += length
                ln[3] = np.vstack([ln[3], p1, p2])
                break
        else:
            lines.append([th, rho, length, np.vstack([p1, p2])])

    ranked = []
    for th, rho, length, pts in lines:
        t = np.array([-np.sin(th), np.cos(th)])
        proj = pts @ t
        a = pts[np.argmin(proj)]
        b = pts[np.argmax(proj)]
        n = np.array([np.cos(th), np.sin(th)])
        # snap the endpoints onto the fitted line so sampling stays on it
        a = a - (a @ n - rho) * n
        b = b - (b @ n - rho) * n
        sup = max(side_support_two_sided(a, b, gx, gy))
        ranked.append(([th, rho, length], sup * np.linalg.norm(b - a)))
    ranked.sort(key=lambda r: -r[1])
    return [r[0] for r in ranked[:keep]]


def side_support_two_sided(a, b, gx, gy, n=60, reach=3, tref=10.0):
    """(pos, neg): mean consistent gradient of one polarity across the segment a-b."""
    t = b - a
    length = np.linalg.norm(t)
    if length < 5:
        return 0.0, 0.0
    t = t / length
    nrm = np.array([-t[1], t[0]])
    pts = a[None] + (b - a)[None] * np.linspace(0.02, 0.98, n)[:, None]
    h, w = gx.shape
    best = np.zeros(n)
    for k in range(-reach, reach + 1):
        q = pts + k * nrm
        xi = np.clip(np.round(q[:, 0]).astype(int), 0, w - 1)
        yi = np.clip(np.round(q[:, 1]).astype(int), 0, h - 1)
        v = gx[yi, xi] * nrm[0] + gy[yi, xi] * nrm[1]
        better = np.abs(v) > np.abs(best)
        best[better] = v[better]
    return float(np.clip(best / tref, 0, 1).mean()), float(np.clip(-best / tref, 0, 1).mean())


def _intersect(l1, l2):
    a = np.array([[np.cos(l1[0]), np.sin(l1[0])], [np.cos(l2[0]), np.sin(l2[0])]])
    if abs(np.linalg.det(a)) < 1e-6:
        return None
    return np.linalg.solve(a, np.array([l1[1], l2[1]]))


def quads_from_lines(lines, shape):
    h, w = shape[:2]
    min_sep = 0.10 * min(h, w)
    pairs = []
    for i, j in combinations(range(len(lines)), 2):
        li, lj = lines[i], lines[j]
        if _angdiff(li[0], lj[0]) > np.radians(20):
            continue
        ni = np.array([np.cos(li[0]), np.sin(li[0])])
        pj = lj[1] * np.array([np.cos(lj[0]), np.sin(lj[0])])
        if abs(pj @ ni - li[1]) < min_sep:
            continue
        pairs.append((i, j))

    out = []
    for (a, b), (c, d) in combinations(pairs, 2):
        if len({a, b, c, d}) < 4:
            continue
        ang = _angdiff((lines[a][0] + lines[b][0]) / 2, (lines[c][0] + lines[d][0]) / 2)
        if not np.radians(50) <= ang <= np.radians(90):
            continue
        pts = [_intersect(lines[a], lines[c]), _intersect(lines[a], lines[d]),
               _intersect(lines[b], lines[d]), _intersect(lines[b], lines[c])]
        if any(p is None for p in pts):
            continue
        q = np.array(pts, dtype="float32")
        if q[:, 0].min() < -0.1 * w or q[:, 0].max() > 1.1 * w \
                or q[:, 1].min() < -0.1 * h or q[:, 1].max() > 1.1 * h:
            continue
        out.append(q)
    return out


def quads_from_contours(gray: np.ndarray):
    """Backup candidates: outlines of bright/dark blobs and edge maps."""
    g = cv2.GaussianBlur(gray, (5, 5), 0)
    k = np.ones((3, 3), np.uint8)
    big = np.ones((15, 15), np.uint8)
    med = float(np.median(g))
    _, otsu = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    maps = [cv2.dilate(cv2.Canny(g, int(0.66 * med), int(min(255, 1.33 * med))), k, iterations=2),
            cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, big),
            cv2.morphologyEx(255 - otsu, cv2.MORPH_CLOSE, big)]
    out = []
    for m in maps:
        cnts, _ = cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:6]:
            hull = cv2.convexHull(c)
            peri = cv2.arcLength(hull, True)
            for eps in (0.02, 0.03, 0.05):
                approx = cv2.approxPolyDP(hull, eps * peri, True)
                if len(approx) == 4:
                    out.append(approx.reshape(4, 2).astype("float32"))
                    break
            out.append(cv2.boxPoints(cv2.minAreaRect(hull)).astype("float32"))
    return out


def _quads_from_mask(mask: np.ndarray):
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:3]:
        hull = cv2.convexHull(c)
        peri = cv2.arcLength(hull, True)
        for eps in (0.02, 0.03, 0.05):
            approx = cv2.approxPolyDP(hull, eps * peri, True)
            if len(approx) == 4:
                out.append(approx.reshape(4, 2).astype("float32"))
                break
        out.append(cv2.boxPoints(cv2.minAreaRect(hull)).astype("float32"))
    return out


def quads_from_color(small: np.ndarray):
    """Shapes of regions whose colour differs from the photo border (the background)."""
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype("float32")
    b = 8
    border = np.concatenate([lab[:b].reshape(-1, 3), lab[-b:].reshape(-1, 3),
                             lab[:, :b].reshape(-1, 3), lab[:, -b:].reshape(-1, 3)])
    dist = np.linalg.norm(lab - np.median(border, axis=0), axis=2)
    dist = cv2.normalize(dist, None, 0, 255, cv2.NORM_MINMAX).astype("uint8")
    _, m = cv2.threshold(cv2.GaussianBlur(dist, (7, 7), 0), 0, 255,
                         cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return _quads_from_mask(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8)))


def quads_from_grabcut(small: np.ndarray):
    """Slow last resort: GrabCut foreground, assuming the card is not touching the border."""
    h, w = small.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    rect = (int(0.03 * w), int(0.03 * h), int(0.94 * w), int(0.94 * h))
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(small, mask, rect, bgd, fgd, 5, cv2.GC_INIT_WITH_RECT)
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype("uint8")
    return _quads_from_mask(cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)))


# ---------------------------------------------------------------- refinement
def _line_through(a, b):
    """Normal-form line (theta, rho) through points a and b."""
    d = b - a
    th = (np.arctan2(d[1], d[0]) + np.pi / 2) % np.pi
    n = np.array([np.cos(th), np.sin(th)])
    return [th, float(a @ n)]


def _best_side(a, b, centre, gx, gy, shifts, tilts):
    """Try sliding (shifts, px) and tilting (tilts, degrees) the side a-b; return the best."""
    mid = (a + b) / 2
    half = (b - a) / 2
    t = (b - a) / (np.linalg.norm(b - a) + 1e-9)
    nrm = np.array([-t[1], t[0]])
    best, best_s = (a, b), -1.0
    for dn in shifts:
        for da in np.radians(tilts):
            c, sn = np.cos(da), np.sin(da)
            h2 = np.array([[c, -sn], [sn, c]]) @ half
            a2, b2 = mid + dn * nrm - h2, mid + dn * nrm + h2
            sc = side_support(a2, b2, centre, gx, gy)
            if sc > best_s + 1e-6:
                best, best_s = (a2, b2), sc
    return best


def refine_quad(q: np.ndarray, gx, gy, shape, shift=30, tilt=5, passes=1):
    """Slide and tilt every side to where it follows the strongest consistent edge."""
    q = q.copy()
    for _ in range(passes):
        centre = q.mean(axis=0)
        sides = []
        for i in range(4):
            a, b = q[i], q[(i + 1) % 4]
            a, b = _best_side(a, b, centre, gx, gy,                      # coarse
                              np.arange(-shift, shift + 1, 6), np.arange(-tilt, tilt + 0.1, 2.5))
            a, b = _best_side(a, b, centre, gx, gy,                      # fine
                              np.arange(-5, 6, 1), np.arange(-1.25, 1.26, 0.625))
            sides.append(_line_through(a, b))
        pts = [_intersect(sides[i - 1], sides[i]) for i in range(4)]
        if any(p is None for p in pts):
            return q
        q = np.array(pts, dtype="float32")
    return q


# ---------------------------------------------------------------- main detection
def find_card_quad(img: np.ndarray, assume_cropped: bool = False, use_grabcut: bool = True):
    """Return (4x2 corners in original coordinates or None, method, score)."""
    h, w = img.shape[:2]
    if assume_cropped:      # the photo already is the card (e.g. a scan or specimen)
        return np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype="float32"), "assume_cropped", 1.0
    scale = WORK_SIZE / max(h, w)
    small = cv2.resize(img, None, fx=scale, fy=scale)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gx, gy = gradients(gray)

    def best_of(sources):
        scored = []
        for name, cands in sources:
            for q in cands:
                sc = score_quad(q, small.shape, gx, gy)
                if sc > 0:
                    scored.append((sc, name, q))
        scored.sort(key=lambda x: -x[0])
        seen, shortlist = set(), []
        for sc, name, q in scored:                      # drop near-duplicate shapes
            key = tuple((np.round(q / 25).astype(int)).ravel().tolist())
            if key not in seen:
                seen.add(key)
                shortlist.append((name, q))
            if len(shortlist) >= 20:
                break
        top, top_score, top_name = None, 0.0, "none"
        for name, q in shortlist:                       # snap each to the nearest real edges
            r = refine_quad(q, gx, gy, small.shape)
            rs = score_quad(r, small.shape, gx, gy)
            if rs > top_score:
                top, top_score, top_name = r, rs, name
        return top, top_score, top_name

    best, best_score, method = best_of([
        ("lines", quads_from_lines(detect_lines(gray, gx, gy), small.shape)),
        ("contours", quads_from_contours(gray)),
        ("color", quads_from_color(small))])
    if best_score < MIN_SCORE and use_grabcut:          # slow fallback
        g_best, g_score, _ = best_of([("grabcut", quads_from_grabcut(small))])
        if g_score > best_score:
            best, best_score, method = g_best, g_score, "grabcut"

    if best is not None:
        again = refine_quad(best, gx, gy, small.shape, shift=10, tilt=2)
        again_score = score_quad(again, small.shape, gx, gy)
        if again_score >= best_score:
            best, best_score = again, again_score

    if best is not None and best_score >= MIN_SCORE:
        return best / scale, method, best_score

    return None, "not_found", best_score


def warp_card(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    rect = order_points(quad)
    width = np.linalg.norm(rect[1] - rect[0])
    height = np.linalg.norm(rect[3] - rect[0])
    if height > width:              # card photographed in portrait: rotate corners
        rect = np.roll(rect, -1, axis=0)
    dst = np.array([[0, 0], [CARD_W - 1, 0],
                    [CARD_W - 1, CARD_H - 1], [0, CARD_H - 1]], dtype="float32")
    m = cv2.getPerspectiveTransform(rect, dst)
    return cv2.warpPerspective(img, m, (CARD_W, CARD_H))


_FACE = None


def _face_area(card: np.ndarray) -> int:
    """Area of the biggest upright face found in the left half of the card (0 if none)."""
    global _FACE
    if not hasattr(cv2, "CascadeClassifier"):       # some OpenCV builds ship without it
        return 0
    if _FACE is None:
        _FACE = cv2.CascadeClassifier(getattr(getattr(cv2, "data", None), "haarcascades", "") +
                                      "haarcascade_frontalface_default.xml")
    if _FACE.empty():                               # cascade file missing in this OpenCV build
        return 0
    g = cv2.resize(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY), (500, 315))
    faces = _FACE.detectMultiScale(g, 1.1, 4, minSize=(50, 50))
    return max([fw * fh for (fx, fy, fw, fh) in faces if fx + fw / 2 < 250], default=0)


def fix_orientation(card: np.ndarray, side: str):
    """Rotate the warped card by 180 degrees if it is upside down. Returns (card, note)."""
    flipped = cv2.rotate(card, cv2.ROTATE_180)
    gray = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY)
    third = card.shape[0] * 38 // 100

    if side == "back":
        # the MRZ (dense black text) sits at the bottom of the back
        top = float(np.mean(gray[:third] < 100))
        bottom = float(np.mean(gray[-third:] < 100))
        if max(top, bottom) < 0.01 or max(top, bottom) < 1.3 * min(top, bottom):
            return card, "orientation unsure"
        return (flipped, "rotated 180") if top > bottom else (card, "ok")

    # front: the big portrait is on the left; try both orientations
    a, b = _face_area(card), _face_area(flipped)
    if a != b:
        return (flipped, "rotated 180") if b > a else (card, "ok")
    # no face found either way: the header band is pinker than the bottom edge
    def pinkness(img):
        h = img.shape[0] * 15 // 100
        return float(img[:h, :, 2].mean() - img[:h, :, 1].mean())
    pa, pb = pinkness(card), pinkness(flipped)
    if abs(pa - pb) < 3:
        return card, "orientation unsure"
    return (flipped, "rotated 180") if pb > pa else (card, "ok")


def quality_check(card: np.ndarray) -> dict:
    gray = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY)
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    glare = float(np.mean(gray > 245))
    problems = []
    if blur < BLUR_MIN:
        problems.append("blurry")
    if glare > GLARE_MAX:
        problems.append("glare")
    return {"blur": round(blur, 1), "glare": round(glare, 3),
            "ok": not problems, "problems": problems}


def draw_debug(img: np.ndarray, quad, score: float) -> np.ndarray:
    dbg = img.copy()
    t = max(2, img.shape[1] // 200)
    if quad is not None:
        pts = order_points(quad).astype(int)
        cv2.polylines(dbg, [pts], True, (0, 255, 0), t)
        for p in pts:
            cv2.circle(dbg, tuple(int(v) for v in p), t * 3, (0, 0, 255), -1)
    else:
        cv2.putText(dbg, "CARD NOT FOUND", (10, 40), cv2.FONT_HERSHEY_SIMPLEX,
                    max(0.6, img.shape[1] / 800), (0, 0, 255), t)
    return dbg


def process(path: Path, assume_cropped: bool = False, side: str = "front"):
    return process_image(cv2.imread(str(path)), assume_cropped, side)


def process_image(img, assume_cropped: bool = False, side: str = "front"):
    """The same on an image already in memory (BGR array, or None when it could not be read)."""
    if img is None:
        return None, None, {"error": "unreadable file"}
    quad, method, score = find_card_quad(img, assume_cropped)
    debug = draw_debug(img, quad, score)
    if quad is None:
        return None, debug, {"method": method, "score": score, "blur": 0, "glare": 0,
                             "ok": False, "problems": ["card not found"]}
    card = warp_card(img, quad)
    card, orient = fix_orientation(card, side)
    report = quality_check(card)
    report.update(method=method, score=score, orient=orient)
    return card, debug, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", default="data/raw")
    ap.add_argument("--out", dest="dst", default="data/warped")
    ap.add_argument("--debug", default="data/debug")
    ap.add_argument("--cropped", action="store_true",
                    help="photos are already cropped cards: skip detection, just resize")
    args = ap.parse_args()

    src, dst, dbg = Path(args.src), Path(args.dst), Path(args.debug)
    print(f"{'file':<24}{'method':<17}{'score':>6}{'blur':>8}{'glare':>8}  {'orientation':<19}status")
    for side in ("front", "back"):
        folder = src / side
        if not folder.exists():
            print(f"(missing folder: {folder})")
            continue
        (dst / side).mkdir(parents=True, exist_ok=True)
        (dbg / side).mkdir(parents=True, exist_ok=True)
        for p in sorted(f for f in folder.iterdir() if f.suffix.lower() in EXTS):
            card, debug, r = process(p, args.cropped, side)
            if debug is None:
                print(f"{p.name:<24}{r['error']}")
                continue
            cv2.imwrite(str(dbg / side / f"{p.stem}_debug.jpg"), debug)
            if card is not None:
                cv2.imwrite(str(dst / side / f"{p.stem}.jpg"), card)
            status = "OK" if r["ok"] else "REJECT: " + ", ".join(r["problems"])
            print(f"{p.name:<24}{r['method']:<17}{r['score']:>6.2f}"
                  f"{r['blur']:>8}{r['glare']:>8}  {r.get('orient', '-'):<19}{status}")


if __name__ == "__main__":
    main()