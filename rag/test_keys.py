"""Rotation of several Gemini keys: no network, urlopen is replaced."""
import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from rag import gemini


def http_error(code, message="x"):
    return urllib.error.HTTPError("u", code, "e", {}, io.BytesIO(json.dumps({"error": {"message": message}}).encode()))


class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def ok():
    return Resp(b'{"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}')


class Keys(unittest.TestCase):
    def setUp(self):
        gemini._COOL.clear(); gemini._DEAD.clear(); gemini._RR[0] = 0
        p = mock.patch.dict(os.environ, {"GEMINI_API_KEYS": "k1, k2;k3", "GEMINI_API_KEY": "k1", "GOOGLE_API_KEY": ""})
        p.start(); self.addCleanup(p.stop)
        t = mock.patch("time.sleep"); t.start(); self.addCleanup(t.stop)

    def used(self, behaviour, n=1):
        seen = []

        def fake(req, timeout=0):
            seen.append(req.headers["X-goog-api-key"])
            r = behaviour(seen[-1], len(seen))
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch("urllib.request.urlopen", fake):
            for _ in range(n):
                gemini._post("m", {}, None)
        return seen

    def test_keys_are_read_without_duplicates(self):
        self.assertEqual(gemini.api_keys(), ["k1", "k2", "k3"])
        self.assertEqual(gemini.key_status()["configured"], 3)

    def test_calls_rotate_between_keys(self):
        self.assertEqual(self.used(lambda k, n: ok(), n=4), ["k1", "k2", "k3", "k1"])

    def test_a_key_over_quota_rests_and_the_next_one_answers_at_once(self):
        seen = self.used(lambda k, n: http_error(429) if k == "k1" else ok())
        self.assertEqual(seen, ["k1", "k2"])
        self.assertEqual(gemini.key_status()["usable"], 2)
        self.assertNotIn("k1", self.used(lambda k, n: ok(), n=4))        # still resting

    def test_a_rejected_key_is_dropped(self):
        seen = self.used(lambda k, n: http_error(400, "API key not valid") if k == "k1" else ok(), n=3)
        self.assertEqual(seen[0], "k1")
        self.assertNotIn("k1", seen[1:])
        self.assertEqual(gemini.api_keys(), ["k1", "k2", "k3"])          # the configuration itself is untouched

    def test_one_key_behaves_as_before(self):
        os.environ["GEMINI_API_KEYS"] = ""
        os.environ["GEMINI_API_KEY"] = "solo"
        seen = self.used(lambda k, n: http_error(429) if n < 3 else ok())
        self.assertEqual(seen, ["solo"] * 3)

    def test_all_keys_failing_raises(self):
        with self.assertRaises(gemini.GeminiError):
            self.used(lambda k, n: http_error(429))

    def test_status_never_contains_a_key(self):
        self.assertNotIn("k1", json.dumps(gemini.key_status()))


if __name__ == "__main__":
    unittest.main()
