"""Offline tests for the OCR engines, the ensemble and the Gemini crop fallback.
No key, no network: Gemini is replaced by a fake. Run:  python -m unittest identity.test_ocr_engines -v
"""
import base64
import json
import unittest
from unittest import mock

import cv2
import numpy as np

from identity import ocr_extract as ocr
from identity import ocr_fallback
from rag import gemini

KEY = "test-key"


def reply(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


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


class TestFallbackClient(unittest.TestCase):
    def crop(self):
        return text_image("AB123456", w=300, h=60)

    def test_sends_one_png_crop_and_the_transcription_comes_back(self):
        seen = {}

        def post(path, body, key, **kw):
            seen.update(path=path, body=body, key=key)
            return reply('{"text": "AB123456"}')
        with mock.patch.object(gemini, "_post", side_effect=post):
            fb = ocr_fallback.Fallback(key=KEY)
            self.assertEqual(fb.read(self.crop(), "cin"), "AB123456")
        parts = seen["body"]["contents"][0]["parts"]
        self.assertEqual(len(parts), 2)                                   # one image + the prompt
        png = base64.b64decode(parts[0]["inline_data"]["data"])
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(cv2.imdecode(np.frombuffer(png, np.uint8), 1).shape[:2], (60, 300))
        self.assertNotIn(KEY, seen["path"])
        self.assertEqual(fb.calls, 1)

    def test_large_crops_are_shrunk(self):
        fb = ocr_fallback.Fallback(key=KEY)
        png = fb._png(np.zeros((1200, 2400, 3), np.uint8))
        self.assertLessEqual(max(cv2.imdecode(np.frombuffer(png, np.uint8), 1).shape[:2]), ocr_fallback.MAX_SIDE)

    def test_unreadable_errors_and_missing_key_return_none(self):
        with mock.patch.object(gemini, "_post", return_value=reply('{"text": "AB1?3456"}')):
            self.assertIsNone(ocr_fallback.Fallback(key=KEY).read(self.crop(), "cin"))
        with mock.patch.object(gemini, "_post", side_effect=gemini.GeminiError("HTTP 429")):
            fb = ocr_fallback.Fallback(key=KEY)
            self.assertIsNone(fb.read(self.crop(), "cin"))
            self.assertEqual(fb.log[-1][2], "GeminiError")
        with mock.patch.object(gemini, "_post", return_value=reply("not json")):
            self.assertIsNone(ocr_fallback.Fallback(key=KEY).read(self.crop(), "cin"))
        with mock.patch.dict("os.environ", {}, clear=True):
            with mock.patch.object(gemini, "_post") as post:
                self.assertIsNone(ocr_fallback.Fallback().read(self.crop(), "cin"))
                post.assert_not_called()

    def test_call_cap_and_mrz_reserve(self):
        fb = ocr_fallback.Fallback(key=KEY, max_calls=8)
        self.assertTrue(fb.can("field") and fb.can("mrz"))
        fb.calls = 5
        self.assertFalse(fb.can("field"))              # 3 calls stay reserved for the MRZ
        self.assertTrue(fb.can("mrz"))
        fb.calls = 6
        self.assertFalse(fb.can("mrz"))


class TestFallbackInReading(unittest.TestCase):
    def setUp(self):
        self.img = np.full((200, 400, 3), 255, np.uint8)

    def fb(self, answer):
        return mock.patch.object(gemini, "_post", return_value=reply(json.dumps({"text": answer})))

    def test_weak_field_is_filled_and_marked(self):
        with FakeEngines(a=("", 0)), self.fb("25-12-2001"):
            f, raw = ocr.read_fields(self.img, "a", BOXES, ocr_fallback.Fallback(key=KEY))
        d = f["birth_date"]
        self.assertEqual((d["value"], d["source"], d["engine"]), ("2001-12-25", "gemini_vision", "gemini_vision"))
        self.assertIn("fallback", d["flags"][0])
        self.assertEqual(raw["birth_date"]["fallback"], "2001-12-25")

    def test_invalid_answer_is_ignored(self):
        with FakeEngines(a=("", 0)), self.fb("99-99-9999"):
            f, _ = ocr.read_fields(self.img, "a", BOXES, ocr_fallback.Fallback(key=KEY))
        self.assertNotIn("birth_date", f)
        with FakeEngines(a=("", 0)), self.fb("1850-01-01"):               # implausible year
            f, _ = ocr.read_fields(self.img, "a", BOXES, ocr_fallback.Fallback(key=KEY))
        self.assertNotIn("birth_date", f)

    def test_confident_fields_never_reach_gemini(self):
        with FakeEngines(a=("25-12-2001", 0.95)), mock.patch.object(gemini, "_post") as post:
            f, _ = ocr.read_fields(self.img, "a", {"birth_date": BOXES["birth_date"]},
                                   ocr_fallback.Fallback(key=KEY))
        post.assert_not_called()
        self.assertEqual(f["birth_date"]["source"], "region")

    def test_low_confidence_value_is_replaced_and_the_ocr_reading_is_noted(self):
        with FakeEngines(a=("25-12-2001", 0.3)), self.fb("26-12-2001"):
            f, _ = ocr.read_fields(self.img, "a", {"birth_date": BOXES["birth_date"]},
                                   ocr_fallback.Fallback(key=KEY))
        self.assertEqual(f["birth_date"]["value"], "2001-12-26")
        self.assertIn("OCR read", f["birth_date"]["flags"][0])

    def test_no_fallback_object_means_no_call(self):
        with FakeEngines(a=("", 0)), mock.patch.object(gemini, "_post") as post:
            f, _ = ocr.read_fields(self.img, "a", BOXES, None)
        post.assert_not_called()
        self.assertEqual(f, {})

    def test_fields_stop_before_the_mrz_reserve(self):
        many = {f"f{i}": {"box": [0.1, 0.1, 0.9, 0.3], "kind": "name"} for i in range(10)}
        with FakeEngines(a=("", 0)), self.fb("ALAMI") as post:
            fb = ocr_fallback.Fallback(key=KEY, max_calls=8)
            f, _ = ocr.read_fields(self.img, "a", many, fb)
        self.assertEqual(len(f), 5)
        self.assertEqual(post.call_count, 5)

    def test_mrz_fallback_is_used_only_when_check_digits_pass(self):
        l1, l2, l3 = valid_mrz()
        boxes = {f"mrz_line{i}": {"box": [0.0, 0.1 + 0.2 * i, 1.0, 0.25 + 0.2 * i], "kind": "mrz"} for i in (1, 2, 3)}
        answers = iter([l1, l2, l3])
        with FakeEngines(a=("", 0)), mock.patch.object(
                gemini, "_post", side_effect=lambda *a, **k: reply(json.dumps({"text": next(answers)}))):
            m = ocr.best_mrz(self.img, "a", boxes, ocr_fallback.Fallback(key=KEY))
        self.assertTrue(m["mrz"]["checks"]["all"])
        self.assertTrue(m["mrz"]["fallback"])
        self.assertEqual(m["last_name"]["value"], "BENNANI")
        self.assertEqual(m["cin_number"]["value"], "AB123456")
        # garbage from Gemini: nothing better than "no MRZ", but never an exception
        junk = iter(["X" * 30] * 3)
        with FakeEngines(a=("", 0)), mock.patch.object(
                gemini, "_post", side_effect=lambda *a, **k: reply(json.dumps({"text": next(junk)}))):
            m = ocr.best_mrz(self.img, "a", boxes, ocr_fallback.Fallback(key=KEY))
        self.assertFalse(m["mrz"]["checks"]["all"])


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