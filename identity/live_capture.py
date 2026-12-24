"""Live CIN capture with a guide box: hold the card inside the frame, it is captured automatically.

Usage:
    python -m identity.live_capture                 # webcam 0: front, then back
    python -m identity.live_capture --ocr           # ...then read both sides and print the fields
    python -m identity.live_capture --camera 1      # another webcam
    python -m identity.live_capture --engine paddle --ocr

Keys:   SPACE = capture now (uses the plain guide crop if no card outline is found)
        R     = retake the current side        ESC = quit

How it works
  * A guide rectangle with the card's ratio (1.586) is drawn in the middle of the picture.
  * Every frame is checked: sharp enough, no glare, held still. The frame turns green when all is well.
  * After ~1 s of good frames, the sharpest one is kept. The card outline is then searched INSIDE the guide
    area (card_detect.find_card_quad); if it is found the card is warped flat to 1000x630, otherwise the
    capture is refused (press SPACE to force the plain crop).
  * Output: data/live/front.jpg and data/live/back.jpg (flat cards, same format as data/warped/).
"""
import argparse
import json
import time
from pathlib import Path

import cv2
import numpy as np

from identity import card_detect as cd

OUT = Path("data/live")
GOOD_FRAMES = 8             # consecutive good frames before an automatic capture
HOLD_SECONDS = 1.5          # ...and they must last at least this long (time to settle the card)
WARMUP_SECONDS = 1.5        # ignore the first moments (webcam exposure/focus still adjusting)
ALIGN_MIN = 0.45            # how well the card edges must follow the guide frame (0..1)
CORNER_TOL = 0.07           # the detected card corners must be within this fraction of the guide width
STEADY_MAX = 4.0            # mean grey-level change between two frames; above = moving
MIN_SHARP = 40.0            # Laplacian variance of the guide area (webcams are softer than phone photos)
MARGIN = 0.10               # extra border around the guide kept for the outline search


def guide_rect(w, h, fill=0.78):
    """Largest centred rectangle with the card ratio that fills `fill` of the picture."""
    gh = min(h * fill, w * fill / cd.CARD_RATIO)
    gw = gh * cd.CARD_RATIO
    x0, y0 = int((w - gw) / 2), int((h - gh) / 2)
    return x0, y0, int(gw), int(gh)


def crop(frame, rect, margin=0.0):
    x, y, w, h = rect
    mx, my = int(w * margin), int(h * margin)
    H, W = frame.shape[:2]
    return frame[max(0, y - my): min(H, y + h + my), max(0, x - mx): min(W, x + w + mx)]


def frame_state(frame, rect, prev_small):
    """(sharpness, glare, motion, small grey image) of the guide area."""
    g = cv2.cvtColor(crop(frame, rect), cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (640, int(640 / cd.CARD_RATIO)))
    sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    glare = float(np.mean(g > 245))
    small = cv2.resize(g, (64, 40)).astype("float32")
    motion = float(np.mean(np.abs(small - prev_small))) if prev_small is not None else 99.0
    return sharp, glare, motion, small


def guide_alignment(frame, rect):
    """0..1: how strongly the four sides of the GUIDE frame follow real edges (= a card lying on it).

    The worst side is ignored so that a finger covering one edge does not spoil it."""
    h, w = frame.shape[:2]
    scale = cd.WORK_SIZE / max(h, w)
    gray = cv2.cvtColor(cv2.resize(frame, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
    gx, gy = cd.gradients(gray)
    x, y, gw, gh = [v * scale for v in rect]
    q = np.array([[x, y], [x + gw, y], [x + gw, y + gh], [x, y + gh]], dtype="float32")
    centre = q.mean(axis=0)
    sides = sorted(cd.side_support(q[i], q[(i + 1) % 4], centre, gx, gy, reach=8) for i in range(4))
    return float(np.mean(sides[1:]))


def quad_matches_guide(quad, rect, margin=MARGIN):
    """Is the detected card outline (in coordinates of the margin crop) on the guide frame?"""
    x, y, w, h = rect
    ox, oy = x - max(0, x - int(w * margin)), y - max(0, y - int(h * margin))
    guide = np.array([[ox, oy], [ox + w, oy], [ox + w, oy + h], [ox, oy + h]], dtype="float32")
    q = cd.order_points(quad)
    return float(np.mean(np.linalg.norm(q - guide, axis=1))) <= CORNER_TOL * w


def extract_card(frame, rect, side, force=False):
    """Warp the card out of the guide area. Returns (card or None, message)."""
    area = crop(frame, rect, MARGIN)
    quad, method, score = cd.find_card_quad(area, use_grabcut=False)
    if quad is not None and not force and not quad_matches_guide(quad, rect):
        return None, "card found but not on the frame - line its edges up with the green frame"
    if quad is not None:
        card = cd.warp_card(area, quad)
        msg = f"outline found ({method}, {score:.2f})"
    elif force:
        card = cv2.resize(crop(frame, rect), (cd.CARD_W, cd.CARD_H))
        msg = "no outline: plain guide crop"
    else:
        return None, "card outline not found - fill the frame, use a plain background"
    card, orient = cd.fix_orientation(card, side)
    return card, f"{msg}; orientation {orient}"


def draw_hud(frame, rect, color, lines, progress):
    x, y, w, h = rect
    t = max(2, frame.shape[1] // 400)
    cv2.rectangle(frame, (x, y), (x + w, y + h), color, t)
    L = int(0.08 * w)
    for (cx, cy, dx, dy) in ((x, y, 1, 1), (x + w, y, -1, 1), (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
        cv2.line(frame, (cx, cy), (cx + dx * L, cy), color, t * 3)
        cv2.line(frame, (cx, cy), (cx, cy + dy * L), color, t * 3)
    for i, text in enumerate(lines):
        cv2.putText(frame, text, (20, 36 + 32 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (0, 0, 0), 4)
        cv2.putText(frame, text, (20, 36 + 32 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (255, 255, 255), 2)
    cv2.rectangle(frame, (x, y + h + 12), (x + int(w * progress), y + h + 24), color, -1)


class SideCapturer:
    """Checks every frame (sharp, no glare, still), keeps the sharpest good one, then extracts the card.

    Used by the OpenCV window (this file) and by the Streamlit app. Call step(frame) for each frame."""

    def __init__(self, side, min_sharp=MIN_SHARP):
        self.side, self.min_sharp = side, min_sharp
        self.reset()

    def reset(self):
        self.prev, self.good, self.best, self.status, self.last_try = None, 0, None, "", 0.0
        self.started, self.good_since, self.align = time.time(), None, 0.0

    def step(self, frame, force=False, draw=True):
        """Returns (annotated frame or None, flat card or None, list of problems)."""
        h, w = frame.shape[:2]
        rect = guide_rect(w, h)
        sharp, glare, motion, self.prev = frame_state(frame, rect, self.prev)
        self.align = guide_alignment(frame, rect)
        problems = []
        if time.time() - self.started < WARMUP_SECONDS:
            problems.append("camera starting...")
        if self.align < ALIGN_MIN:
            problems.append("place the card inside the green frame, edges on the lines")
        if sharp < self.min_sharp:
            problems.append("too blurry - move back a little / hold still")
        if glare > cd.GLARE_MAX:
            problems.append("glare - tilt the card")
        if motion > STEADY_MAX:
            problems.append("hold steady")
        if problems:
            self.good, self.best, self.good_since = 0, None, None
        else:
            self.good += 1
            self.good_since = self.good_since or time.time()
            if self.best is None or sharp > self.best[0]:
                self.best = (sharp, frame.copy())

        card = None
        held = self.good_since is not None and time.time() - self.good_since >= HOLD_SECONDS
        if force or (self.good >= GOOD_FRAMES and held and time.time() - self.last_try > 1.0):
            src = self.best[1] if self.best is not None else frame
            card, self.status = extract_card(src, rect, self.side, force=force)
            self.last_try = time.time()
            if card is None:
                self.good, self.best, self.good_since = 0, None, None
            else:
                rep = cd.quality_check(card)
                print(f"{self.side}: {self.status}; blur {rep['blur']}, glare {rep['glare']}"
                      + ("" if rep["ok"] else f"  WARNING: {', '.join(rep['problems'])}"))

        view = None
        if draw:
            view = frame.copy()
            color = (0, 200, 0) if not problems else (0, 165, 255)
            draw_hud(view, rect, color,
                     [f"Show the {self.side.upper()} of your CIN inside the frame"]
                     + (problems[:1] or ["perfect - hold it"]) + ([self.status] if self.status else []),
                     min(1.0, (time.time() - self.good_since) / HOLD_SECONDS) if self.good_since else 0.0)
        return view, card, problems


def open_camera(source="0"):
    """Webcam index ('0') or a video file path (for tests). Tries several backends; returns a cap
    that may be closed (check cap.isOpened()) instead of raising."""
    import os
    src = int(source) if str(source).isdigit() else str(source)
    if not isinstance(src, int):
        return cv2.VideoCapture(src)
    backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if os.name == "nt" else [cv2.CAP_ANY]
    for be in backends:
        cap = None
        try:
            cap = cv2.VideoCapture(src, be)
            if not cap.isOpened():
                cap.release(); continue
            for prop, val in ((cv2.CAP_PROP_FRAME_WIDTH, 1280), (cv2.CAP_PROP_FRAME_HEIGHT, 720)):
                try: cap.set(prop, val)
                except cv2.error: pass  # some drivers refuse the resolution; keep the default
            ok, _ = cap.read()
            if ok: return cap
            cap.release()
        except cv2.error:
            if cap is not None: cap.release()
    return cv2.VideoCapture()  # closed capture: callers show an error message


def capture_side(cap, side, args):
    """OpenCV-window loop for one side of the card. Returns the flat card image or None (quit)."""
    cap_state = SideCapturer(side, args.min_sharp)
    t_start = time.time()
    while True:
        ok, frame = cap.read()
        if not ok:
            if args.headless:
                return None
            raise SystemExit("Cannot read from the camera/video.")
        key = -1
        forced = False
        if not args.headless:
            key = cv2.waitKey(1) & 0xFF
            forced = key == 32
        if key == 27:
            return None
        if key in (ord("r"), ord("R")):
            cap_state.reset()
        view, card, _ = cap_state.step(frame, force=forced, draw=not args.headless)
        if view is not None:
            cv2.imshow("FundPilot - live capture", cv2.flip(view, 1) if args.mirror else view)
        if card is not None:
            return card
        if args.headless and time.time() - t_start > args.timeout:
            print(f"{side}: nothing captured ({cap_state.status or 'no good frames'})")
            return None


def read_card(front, back, engine):
    from identity import ocr_extract as ocr
    layout = ocr.load_layout()
    f = ocr.read_front(front, engine, layout)
    b = ocr.read_back(back, engine, layout)
    ocr.crosscheck_with_mrz([f, b])
    merged = ocr.merge_sides(f, b)
    return merged, f["flags"] + b["flags"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", default="0", help="webcam index, or a video file (for tests)")
    ap.add_argument("--sides", nargs="+", default=["front", "back"], choices=["front", "back"])
    ap.add_argument("--ocr", action="store_true", help="read the fields after capturing")
    ap.add_argument("--engine", default="tesseract", choices=["tesseract", "paddle"])
    ap.add_argument("--min-sharp", type=float, default=MIN_SHARP)
    ap.add_argument("--mirror", action="store_true", help="show a mirrored preview (feels natural, text looks reversed)")
    ap.add_argument("--headless", action="store_true", help="no window (tests)")
    ap.add_argument("--timeout", type=float, default=20.0, help="seconds per side in --headless mode")
    args = ap.parse_args()

    cap = open_camera(args.camera)
    if not cap.isOpened():
        raise SystemExit("Cannot open the camera. Use the photo upload in app.py instead.")
    OUT.mkdir(parents=True, exist_ok=True)

    cards = {}
    for side in args.sides:
        card = capture_side(cap, side, args)
        if card is None:
            print("Stopped.")
            break
        cv2.imwrite(str(OUT / f"{side}.jpg"), card)
        cards[side] = card
    cap.release()
    cv2.destroyAllWindows()

    if args.ocr and "front" in cards and "back" in cards:
        fields, flags = read_card(cards["front"], cards["back"], args.engine)
        print("\n{:<22}{:<34}{:>6}  source".format("field", "value", "conf"))
        for k, v in fields.items():
            print(f"{k:<22}{str(v['value']):<34}{v['conf']:>6.0%}  {v['source']}" + ("  !" if v.get("flags") else ""))
        for fl in flags:
            print("flag:", fl)
        (OUT / "result.json").write_text(json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nSaved {OUT / 'result.json'}")
    elif cards:
        print(f"Saved {', '.join(str(OUT / (s + '.jpg')) for s in cards)}")


if __name__ == "__main__":
    main()