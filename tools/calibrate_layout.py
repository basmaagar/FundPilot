"""Draw the field boxes on YOUR warped cards with the mouse and save them as layout.json.

Usage:
    python -m tools.calibrate_layout
    python -m tools.calibrate_layout --front data/warped/front/cin_front_01.jpg --back data/warped/back/cin_back_01.jpg

For every field a window opens on your card:
    * drag a rectangle around the VALUE only (not the printed label next to it)
    * press ENTER or SPACE to accept it
    * press C to keep the box that is already there (blue)
For the MRZ you draw ONE rectangle around all three lines; it is split into three lines for you.

Then check the result with:   python -m identity.ocr_extract --show-layout
and run the OCR as usual:     python -m identity.ocr_extract --gt data/ground_truth.json

Needs the normal opencv-python (windows), not opencv-python-headless.
"""
import argparse
import copy
import json
from pathlib import Path

import cv2

from identity.ocr_extract import EXTS, LAYOUT_FILE, load_layout

PROMPT = {
    "last_name": "LAST NAME (family name)", "first_name": "FIRST NAME",
    "birth_date": "BIRTH DATE", "birth_place": "BIRTH PLACE", "cin_number": "CIN NUMBER",
    "expiry_date": "EXPIRY DATE", "civil_status_number": "CIVIL STATUS NUMBER",
    "card_number": "CARD NUMBER (like VSI99998)", "sex": "SEX (the letter M or F)",
    "father_name": "FATHER'S NAME", "mother_name": "MOTHER'S NAME", "address": "ADDRESS",
    "mrz_line1": "the whole MRZ: all THREE lines in one box",
}


def first_card(side: str):
    folder = Path("data/warped") / side
    cards = sorted(p for p in folder.iterdir() if p.suffix.lower() in EXTS) if folder.exists() else []
    return cards[0] if cards else None


def ask_box(img, key, current):
    """Show the card, let the user drag a box. Returns [x0, y0, x1, y1] as fractions, or None."""
    H, W = img.shape[:2]
    view = img.copy()
    x0, y0, x1, y1 = current
    cv2.rectangle(view, (int(x0 * W), int(y0 * H)), (int(x1 * W), int(y1 * H)), (255, 120, 0), 2)
    text = f"Drag a box around: {PROMPT.get(key, key)}   [ENTER = accept, C = keep blue box]"
    cv2.rectangle(view, (0, 0), (W, 26), (255, 255, 255), -1)
    cv2.putText(view, text, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 200), 1, cv2.LINE_AA)
    x, y, w, h = cv2.selectROI("calibrate_layout", view, showCrosshair=False, fromCenter=False)
    if w < 5 or h < 5:
        return None
    return [round(x / W, 3), round(y / H, 3), round((x + w) / W, 3), round((y + h) / H, 3)]


def calibrate_side(img, side_layout):
    done = []
    for key, spec in side_layout.items():
        if key in ("mrz_line2", "mrz_line3"):
            continue
        box = ask_box(img, key, spec["box"])
        if box is None:
            print(f"  {key}: kept")
            continue
        if key == "mrz_line1":                          # one box for the block, split in three lines
            x0, y0, x1, y1 = box
            step = (y1 - y0) / 3
            for i in (1, 2, 3):
                side_layout[f"mrz_line{i}"]["box"] = [x0, round(y0 + (i - 1) * step, 3), x1, round(y0 + i * step, 3)]
        else:
            spec["box"] = box
        done.append(key)
        print(f"  {key}: {box}")
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--front", help="warped front photo to draw on")
    ap.add_argument("--back", help="warped back photo to draw on")
    args = ap.parse_args()

    layout = copy.deepcopy(load_layout())
    for side, given in (("front", args.front), ("back", args.back)):
        path = Path(given) if given else first_card(side)
        if path is None or not path.exists():
            print(f"No warped {side} photo found: run card_detect.py first, or pass --{side}.")
            continue
        img = cv2.imread(str(path))
        print(f"\n{side.upper()}: {path}")
        try:
            calibrate_side(img, layout[side])
        except cv2.error:
            raise SystemExit("This OpenCV cannot open windows (opencv-python-headless?). Run:\n"
                             "  pip uninstall -y opencv-python-headless\n  pip install opencv-python\n"
                             "or edit layout.json by hand.")
        finally:
            cv2.destroyAllWindows()

    LAYOUT_FILE.write_text(json.dumps(layout, indent=2), encoding="utf-8")
    print(f"\nSaved {LAYOUT_FILE}. Check it with:  python -m identity.ocr_extract --show-layout")


if __name__ == "__main__":
    main()
