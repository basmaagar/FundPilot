"""Offline tests of the confirmation email (a fake n8n runs on localhost). Run:  python -m unittest delivery.test_receipt -v"""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from delivery import Delivery, DeliveryError, DeliveryServer
from delivery import receipt as R
from submitter import history

SECRET = "test-secret-123"
TO = "me@example.com"
DOCS = [("Business_plan.docx", "ab" * 32), ("Plan_de_financement.docx", "cd" * 32)]


class FakeN8n:
    def __init__(self, code=200):
        self.calls, self.code = [], code
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                outer.calls.append({"headers": {k.lower(): v for k, v in self.headers.items()}, "path": self.path, "body": json.loads(self.rfile.read(n))})
                self.send_response(outer.code)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/webhook/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def post(url, body, secret=SECRET):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"X-FundPilot-Secret": secret})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class T(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)                  # une autre suite a pu charger le .env : jamais le vrai n8n dans un test
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FUNDPILOT_N8N_RECEIPT_URL", None)
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.n8n = FakeN8n()
        self.d = Delivery(webhook_url=self.n8n.base + "fundpilot-submit", secret=SECRET, out_dir=self.tmp.name)
        self.srv = DeliveryServer(self.d, port=0).start()
        self.d.public_url = f"http://127.0.0.1:{self.srv.port}"

    def tearDown(self):
        self.srv.stop()
        self.n8n.close()
        self.tmp.cleanup()

    def send(self, **kw):
        a = dict(delivery=self.d, recipient=TO, programme="Intelaka", reference="DEMO-2026-ABCDEF12", verified=True, documents=DOCS,
                 cin="AB123456", program_id="intelaka")
        a.update(kw)
        return R.send_receipt(**a)

    def test_goes_to_the_receipt_workflow_with_the_secret_and_no_identity_data(self):
        rec = self.send()
        self.assertEqual(rec["status"], "queued")
        c = self.n8n.calls[0]
        self.assertTrue(c["path"].endswith("/webhook/fundpilot-receipt"))
        self.assertEqual(c["headers"]["x-fundpilot-secret"], SECRET)
        raw = json.dumps(c["body"], ensure_ascii=False)
        self.assertNotIn("AB123456", raw)
        self.assertIn("AB•••456", raw)
        for nope in ("BENNANI", "YOUSSEF", "download_url"):
            self.assertNotIn(nope, raw)
        self.assertIn("DEMO-2026-ABCDEF12", c["body"]["subject"])
        self.assertIn("Business_plan.docx", c["body"]["body"])
        self.assertIn("match what FundPilot sent", c["body"]["body"])

    def test_callback_closes_the_request_like_for_a_pack(self):
        rid = self.send()["request_id"]
        self.assertTrue(rid.startswith("r_"))
        self.assertEqual(post(self.d.public_url + "/callback", {"request_id": rid, "status": "sent"}), 200)
        self.assertEqual(self.d.status(rid)["status"], "sent")
        self.assertEqual(post(self.d.public_url + "/callback", {"request_id": rid, "status": "sent"}), 409)

    def test_the_same_reference_to_the_same_address_is_mailed_once(self):
        first, second = self.send(), self.send(recipient=TO.upper())
        self.assertTrue(second.get("duplicate"))
        self.assertEqual(first["request_id"], second["request_id"])
        self.assertEqual(len(self.n8n.calls), 1)
        self.send(recipient="other@example.com")
        self.assertEqual(len(self.n8n.calls), 2)

    def test_after_a_failure_it_can_be_retried(self):
        rid = self.send()["request_id"]
        post(self.d.public_url + "/callback", {"request_id": rid, "status": "failed", "detail": "Gmail"})
        self.send()
        self.assertEqual(len(self.n8n.calls), 2)

    def test_refusals(self):
        for bad in dict(recipient="nobody"), dict(recipient=""), dict(reference=""), dict(verified=False):
            with self.assertRaises(DeliveryError):
                self.send(**bad)
        self.assertEqual(self.n8n.calls, [])
        d = Delivery(out_dir=self.tmp.name + "/x")
        with self.assertRaises(DeliveryError):
            R.send_receipt(d, TO, "P", "DEMO-1", True, [])

    def test_a_mismatched_receipt_wording_is_honest(self):
        subject, body = R.message("Intelaka", "DEMO-1", "2026-12-17T10:00:00+00:00", False, DOCS)
        self.assertIn("did NOT fully match", body)

    def test_n8n_down_or_erroring_is_reported_not_raised(self):
        d = Delivery(webhook_url="http://127.0.0.1:9/webhook/fundpilot-submit", secret=SECRET, out_dir=self.tmp.name + "/y")
        rec = R.send_receipt(d, TO, "P", "DEMO-1", True, DOCS)
        self.assertEqual(rec["status"], "failed")
        self.n8n.code = 500
        rec = self.send(reference="DEMO-2")
        self.assertEqual(rec["status"], "failed")
        self.assertIn("500", rec["detail"])

    def test_log_keeps_no_personal_data(self):
        self.send()
        text = (self.d.out_dir / "requests.jsonl").read_text(encoding="utf-8")
        for pii in ("AB123456", "AB•••456", TO, "me@"):
            self.assertNotIn(pii, text)
        self.assertIn("example.com", text)

    def test_explicit_url_overrides_the_derived_one(self):
        os.environ["FUNDPILOT_N8N_RECEIPT_URL"] = self.n8n.base + "custom"
        try:
            self.send()
        finally:
            del os.environ["FUNDPILOT_N8N_RECEIPT_URL"]
        self.assertTrue(self.n8n.calls[0]["path"].endswith("/custom"))

    def test_url_is_derived_from_whatever_the_pack_webhook_ends_with(self):
        for given, want in (("http://localhost:5678/webhook/fundpilot-submit", "http://localhost:5678/webhook/fundpilot-receipt"),
                            ("http://localhost:5678/webhook/fundpilot-submit/", "http://localhost:5678/webhook/fundpilot-receipt"),
                            ("http://localhost:5678/webhook/abc-123/webhook/send-pack", "http://localhost:5678/webhook/abc-123/webhook/fundpilot-receipt"),
                            ("http://localhost:5678", None), ("", None)):
            d = Delivery(webhook_url=given or None, secret=SECRET, out_dir=self.tmp.name + "/z")
            self.assertEqual(R.receipt_url(d), want, given)

    def test_mask(self):
        self.assertEqual(R.mask_cin("ab 123456"), "AB•••456")
        self.assertEqual(R.mask_cin("X1"), "X1")
        self.assertEqual(R.mask_cin(None), "")


class TestHistory(unittest.TestCase):
    def test_records_merge_by_reference_and_hold_no_identity(self):
        with tempfile.TemporaryDirectory() as t:
            os.environ["FUNDPILOT_HISTORY"] = t + "/h.jsonl"
            try:
                history.add("DEMO-1", "intelaka", "Intelaka", True, DOCS)
                history.add("DEMO-1", "intelaka", "Intelaka", True, DOCS, email_request="r_x", email_domain="example.com")
                history.add("DEMO-0", "intelaka", "Intelaka", False, [])
                recs = history.all_records()
                self.assertEqual(len(recs), 2)
                r = next(x for x in recs if x["reference"] == "DEMO-1")
                self.assertEqual(r["email_request"], "r_x")
                self.assertTrue(history.has("DEMO-1") and not history.has("DEMO-9"))
                self.assertNotIn("@", (open(t + "/h.jsonl", encoding="utf-8").read()))
            finally:
                del os.environ["FUNDPILOT_HISTORY"]


if __name__ == "__main__":
    unittest.main()