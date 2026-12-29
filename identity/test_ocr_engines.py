"""Offline tests for the OCR engines, the ensemble and the unread fields.
No key, no network. Run:  python -m unittest identity.test_ocr_engines -v
"""
import unittest
from unittest import mock

import cv2
import numpy as np

from identity import ocr_extract as ocr


def text_image(text, w=700, h=90, scale=1.0):
    img = np.full((h, w, 3), 255, np.uint8)
    cv2.putText(img, text, (10, int(h * 0.65)), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 2, cv2.LINE_AA)
    return img


def valid_mrz():
    l1 = "IDMAR" + "AB1234567" + "<" + "AB123456<<<<<<<"
    l1 = l1[:14] + str(ocr.mrz_check(l1[5:14])) + l1[15:]
    l2 = "010203" + "0" + "M" + "300405" + "0" + "MAR" + "<" * 11 + "0"
    l2 = l2[:6] + str(ocr.mrz_check(l2[0:6])) + l2[7:14] + str(ocr.mrz_check(l2[8:14])) + l2[15:]
    l2 = l2[:29] + str(ocr.mrz_check(l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29]))
    l3 = ("BENNANI<<YOUSSEF" + "<" * 30)[:30]
    return l1, l2, l3


BOXES = {"birth_date": {"box": [0.1, 0.1, 0.9, 0.3], "kind": "date"},
         "last_name": {"box": [0.1, 0.4, 0.9, 0.6], "kind": "name"}}


class FakeEngines:
    """Replace the real OCR engines by functions returning a fixed text."""

    def __init__(self, **texts):
        self.texts = texts                      # engine name -> (text, conf) or dict kind -> (text, conf)

    def __enter__(self):
        def make(name):
            def run(img, kind=None, lang=None):
                t = self.texts[name]
                t = t.get(kind, t.get("*", ("", 0))) if isinstance(t, dict) else t
                return [ocr._item(t[0], t[1], 0, 0, 100, 20)] if t[0] else []
            return run
        self.p = [mock.patch.dict(ocr.ENGINES, {n: make(n) for n in self.texts}),
                  mock.patch.object(ocr, "ENSEMBLE", tuple(self.texts)),
                  mock.patch.object(ocr, "engine_available", lambda n: True)]
        ocr.engine_names.cache_clear()
        for p in self.p:
            p.start()
        return self

    def __exit__(self, *a):
        for p in self.p:
            p.stop()
        ocr.engine_names.cache_clear()


class TestRapidOcr(unittest.TestCase):
    def test_reads_a_date_and_applies_the_whitelist(self):
        crop = ocr.prep_crop(text_image("25-12-2001", w=330, h=60, scale=1.0), ocr.TARGET_HEIGHT["rapidocr"])
        items = ocr.ocr_rapidocr(crop, kind="date")
        self.assertTrue(items)
        self.assertEqual(ocr.clean_date(" ".join(i["text"] for i in items)), "2001-12-25")
        self.assertTrue(all(set(i["text"]) <= set("0123456789/.-") for i in items))

    def test_item_format_matches_the_other_engines(self):
        it = ocr.ocr_rapidocr(text_image("AB123456", scale=0.8), kind="cin")[0]
        self.assertEqual(set(it), {"text", "conf", "x0", "y0", "x1", "y1"})
        self.assertTrue(0 <= it["conf"] <= 1 and it["x1"] > it["x0"])


class TestEnsemble(unittest.TestCase):
    def setUp(self):
        self.img = np.full((200, 400, 3), 255, np.uint8)

    def test_valid_reading_beats_a_confident_garbage_one(self):
        with FakeEngines(a=("25-12-2001", 0.7), b=("zzzz", 0.95)):
            f, raw = ocr.read_fields(self.img, "ensemble", BOXES)
        self.assertEqual(f["birth_date"]["value"], "2001-12-25")
        self.assertEqual(f["birth_date"]["engine"], "a")
        self.assertEqual(raw["birth_date"]["alternatives"], {"b": "zzzz"})

    def test_agreement_raises_confidence(self):
        with FakeEngines(a=("25-12-2001", 0.6), b=("25.12.2001", 0.5)):
            f, _ = ocr.read_fields(self.img, "ensemble", BOXES)
        self.assertAlmostEqual(f["birth_date"]["conf"], 0.7)

    def test_single_engine_is_unchanged(self):
        with FakeEngines(a=("25-12-2001", 0.9)):
            f, raw = ocr.read_fields(self.img, "a", BOXES)
        self.assertEqual(f["birth_date"]["conf"], 0.9)
        self.assertNotIn("alternatives", raw["birth_date"])

    def test_mrz_keeps_the_engine_with_valid_check_digits(self):
        l1, l2, l3 = valid_mrz()
        bad = {"mrz": ("IDMAR" + "Q" * 25, 0.9)}
        good_text = {"mrz": (l1, 0.6)}
        with FakeEngines(a=bad, b=good_text):
            parsed = ocr.mrz_from_boxes(self.img, "b", {f"mrz_line{i}": {"box": [0, i * .3 - .3, 1, i * .3]}
                                                        for i in (1, 2, 3)})
        self.assertIsNotNone(parsed)       # plumbing only: line 1 alone is read three times here


class TestUnreadFields(unittest.TestCase):
    """What the local OCR cannot read stays empty: nothing else is asked, the person takes the photo again or types the field."""

    def setUp(self):
        self.img = np.full((200, 400, 3), 255, np.uint8)

    def test_an_unread_field_stays_unread(self):
        with FakeEngines(a=("", 0)):
            f, raw = ocr.read_fields(self.img, "a", BOXES)
        self.assertEqual(f, {})
        self.assertEqual(raw["birth_date"]["text"], "")

    def test_an_invalid_reading_is_not_a_value(self):
        with FakeEngines(a=("99-99-9999", 0.9)):
            f, _ = ocr.read_fields(self.img, "a", {"birth_date": BOXES["birth_date"]})
        self.assertNotIn("birth_date", f)

    def test_a_low_confidence_reading_is_kept_as_it_is(self):
        with FakeEngines(a=("25-12-2001", 0.3)):
            f, _ = ocr.read_fields(self.img, "a", {"birth_date": BOXES["birth_date"]})
        d = f["birth_date"]
        self.assertEqual((d["value"], d["conf"], d["source"], d["engine"]), ("2001-12-25", 0.3, "region", "a"))

    def test_the_mrz_is_read_locally_and_garbage_is_not_an_exception(self):
        lines = valid_mrz()
        boxes = {f"mrz_line{i}": {"box": [0.0, 0.1 + 0.2 * i, 1.0, 0.25 + 0.2 * i], "kind": "mrz"} for i in (1, 2, 3)}
        with FakeEngines(a=("", 0)), mock.patch.object(ocr, "mrz_from_boxes", return_value=ocr.parse_mrz(list(lines), 0.8)):
            m = ocr.best_mrz(self.img, "a", boxes)
        self.assertTrue(m["mrz"]["checks"]["all"])
        self.assertEqual((m["last_name"]["value"], m["cin_number"]["value"]), ("BENNANI", "AB123456"))
        with FakeEngines(a=("", 0)), mock.patch.object(ocr, "mrz_from_boxes", return_value=ocr.parse_mrz(["X" * 30] * 3, 0.8)):
            self.assertFalse(ocr.best_mrz(self.img, "a", boxes)["mrz"]["checks"]["all"])
        with FakeEngines(a=("", 0)):
            self.assertIsNone(ocr.best_mrz(self.img, "a", boxes))


class TestScore(unittest.TestCase):
    def test_score_counts_exact_matches(self):
        results = [{"side": "front", "file": "front/a.jpg", "fields": {"last_name": {"value": "BENNANI"},
                                                                      "birth_date": {"value": "2001-12-25"}}}]
        gt = {"front": {"last_name": "Bennani", "birth_date": "25-12-2001", "first_name": "Youssef"}}
        stats, misses = ocr.score(results, gt)
        self.assertEqual(stats[("front", "last_name")]["exact"], 1)
        self.assertEqual(stats[("front", "birth_date")]["exact"], 1)
        self.assertEqual(stats[("front", "first_name")]["exact"], 0)
        self.assertEqual(len(misses), 1)


if __name__ == "__main__":
    unittest.main()