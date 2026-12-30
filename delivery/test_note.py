"""Offline tests of the note to oneself (a fake n8n runs on localhost). Run:  python -m unittest delivery.test_note -v"""
import json
import os
import tempfile
import unittest
from unittest import mock

from delivery import Delivery, DeliveryError, DeliveryServer
from delivery import note as N
from delivery.test_receipt import SECRET, TO, FakeN8n, post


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
        a = dict(delivery=self.d, recipient=TO, subject="FundPilot : votre piste", body="Piste : Damane Express", program_ids=["damane_express"])
        a.update(kw)
        return N.send_note(**a)

    def test_goes_to_the_receipt_workflow_with_the_secret(self):
        rec = self.send()
        self.assertEqual(rec["status"], "queued")
        self.assertTrue(rec["request_id"].startswith("n_"))
        c = self.n8n.calls[0]
        self.assertTrue(c["path"].endswith("/webhook/fundpilot-receipt"))
        self.assertEqual(c["headers"]["x-fundpilot-secret"], SECRET)
        self.assertEqual(c["body"]["kind"], "note")
        self.assertEqual(c["body"]["recipient"], TO)
        self.assertIn("Damane Express", c["body"]["body"])

    def test_callback_closes_it(self):
        rid = self.send()["request_id"]
        self.assertEqual(post(self.d.public_url + "/callback", {"request_id": rid, "status": "sent"}), 200)
        self.assertEqual(self.d.status(rid)["status"], "sent")

    def test_the_same_note_is_mailed_once_but_a_failure_can_be_retried(self):
        first, second = self.send(), self.send(recipient=TO.upper())
        self.assertTrue(second.get("duplicate"))
        self.assertEqual(len(self.n8n.calls), 1)
        post(self.d.public_url + "/callback", {"request_id": first["request_id"], "status": "failed", "detail": "Gmail"})
        self.send()
        self.assertEqual(len(self.n8n.calls), 2)

    def test_refusals(self):
        for bad in dict(recipient="nobody"), dict(recipient=""), dict(body=""), dict(subject=" "), dict(body="x" * (N.MAX_BODY + 1)):
            with self.assertRaises(DeliveryError):
                self.send(**bad)
        self.assertEqual(self.n8n.calls, [])
        with self.assertRaises(DeliveryError):
            N.send_note(Delivery(out_dir=self.tmp.name + "/x"), TO, "S", "B")

    def test_n8n_down_or_erroring_is_reported_not_raised(self):
        d = Delivery(webhook_url="http://127.0.0.1:9/webhook/fundpilot-submit", secret=SECRET, out_dir=self.tmp.name + "/y")
        self.assertEqual(N.send_note(d, TO, "S", "B")["status"], "failed")
        self.n8n.code = 500
        rec = self.send(body="other")
        self.assertEqual((rec["status"], "500" in rec["detail"]), ("failed", True))

    def test_log_keeps_no_address_and_no_text(self):
        self.send()
        text = (self.d.out_dir / "requests.jsonl").read_text(encoding="utf-8")
        for pii in (TO, "me@", "Damane Express"):
            self.assertNotIn(pii, text)
        self.assertIn("example.com", text)


if __name__ == "__main__":
    unittest.main()
