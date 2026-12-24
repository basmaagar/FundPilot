"""Offline tests for the delivery step (a fake n8n runs on localhost; SMTP is mocked). Run:
    python -m unittest delivery.test_delivery -v"""
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from agents import tools
from agents.graph import Deps
from agents.llm import LLM
from agents.runner import Assistant
from agents.test_agents import IDENT, KB, RETR, SMALL_SARL, TODAY, UNVERIFIED, run
from delivery import Delivery, DeliveryError, DeliveryServer
from delivery import smtp as smtp_mod

SECRET = "test-secret-123"
TO = "advisor@bank.example.com"


class FakeN8n:
    """Records what FundPilot posts; answers with `code`."""

    def __init__(self, code=200):
        self.calls, self.code = [], code
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                outer.calls.append({"headers": dict(self.headers), "body": json.loads(self.rfile.read(n))})
                self.send_response(outer.code)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/webhook/fundpilot-submit"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def confirm(a, thread="t", n="1"):
    """Confirm the n-th ranked program and answer the documents question, so the pack is built."""
    out = a.send(thread, f"confirm {n}")
    if a.state(thread)["stage"] == "prep_docs":
        out = a.send(thread, "all")
    return out


def packs_from_graph():
    a = Assistant(Deps(kb=KB, retriever=RETR, llm=LLM(), today=TODAY))
    run(a, "t", SMALL_SARL + ["enough"])
    confirm(a)
    return a.state("t")["packs"]


def http(method, url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packs = packs_from_graph()
        cls.ids = list(cls.packs)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.n8n = FakeN8n()
        self.servers = []

    def tearDown(self):
        self.n8n.close()
        for s in self.servers:
            s.stop()
        self.tmp.cleanup()

    def make(self, url="auto", smtp=None, **kw):
        d = Delivery(webhook_url=self.n8n.url if url == "auto" else url, secret=SECRET, out_dir=self.tmp.name, smtp=smtp, **kw)
        srv = DeliveryServer(d, port=0).start()
        self.servers.append(srv)
        d.public_url = f"http://127.0.0.1:{srv.port}"
        return d, srv

    def submit(self, d, **kw):
        args = dict(thread="t", packs=self.packs, program_ids=self.ids, recipient=TO, approved=True)
        args.update(kw)
        return d.submit(**args)


class TestDossierInTheZip(Base):
    def test_word_files_travel_in_the_zip_and_the_confirmation_mentions_them(self):
        import json as _json
        from dossier import agent as dag, sample as DS
        prog = next(p for p in KB["programs"] if p["id"] == self.ids[0])
        files = dag.build_all(dag.Dossier(["business_plan", "financing_plan"], DS.SAMPLE_RECORD), prog, IDENT, DS.SAMPLE_PROFILE)["files"]
        d, srv = self.make()
        rec = self.submit(d, dossiers={self.ids[0]: files})
        self.assertEqual(rec["status"], "queued")
        code, data = http("GET", self.n8n.calls[0]["body"]["download_url"])
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertIn(f"{self.ids[0]}/dossier/Business_plan.docx", names)
        self.assertIn(f"{self.ids[0]}/dossier/Rapport_de_preparation.docx", names)
        # a different dossier is a different file, so it is not treated as a duplicate of the first send
        d3, _ = self.make()
        again = self.submit(d3)
        self.assertNotEqual(again["request_id"], rec["request_id"])

    def test_graph_confirmation_counts_the_files(self):
        from dossier import agent as dag, sample as DS
        d, srv = self.make()
        a = Assistant(Deps(kb=KB, retriever=RETR, llm=LLM(), today=TODAY, delivery=d))
        run(a, "t", SMALL_SARL + ["enough"])
        confirm(a)
        pid = list(a.state("t")["packs"])[0]
        prog = next(p for p in KB["programs"] if p["id"] == pid)
        a.set_dossier_files("t", pid, dag.build_all(dag.Dossier(["financing_plan"], DS.SAMPLE_RECORD), prog, IDENT, DS.SAMPLE_PROFILE)["files"])
        out = a.send("t", f"send to {TO}")
        self.assertIn("Word dossier file(s)", out[-1]["text"])
        self.assertNotIn("not built yet", out[-1]["text"])
        a.send("t", "yes")
        code, data = http("GET", self.n8n.calls[-1]["body"]["download_url"])
        self.assertTrue([n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.endswith("Plan_de_financement.docx")])


class TestRoundTrip(Base):
    def test_webhook_carries_no_identity_data_and_zip_is_served_with_a_valid_token(self):
        d, srv = self.make()
        rec = self.submit(d)
        self.assertEqual(rec["status"], "queued")
        call = self.n8n.calls[0]
        self.assertEqual({k.lower(): v for k, v in call["headers"].items()}.get("x-fundpilot-secret"), SECRET)
        raw = json.dumps(call["body"])
        for secret_value in ("BENNANI", "YOUSSEF", "AB123456", "ATLAS"):
            self.assertNotIn(secret_value, raw)
        self.assertEqual(call["body"]["recipient"], TO)
        code, data = http("GET", call["body"]["download_url"])
        self.assertEqual(code, 200)
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        self.assertTrue(any(n.endswith("pack.md") for n in names) and "README.txt" in names)
        self.assertFalse([n for n in names if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))])
        self.assertIn("BENNANI", z.read(next(n for n in names if n.endswith("pack.md"))).decode())
        import hashlib
        self.assertEqual(hashlib.sha256(data).hexdigest(), call["body"]["sha256"])

    def test_bad_or_expired_token_gets_nothing(self):
        d, srv = self.make()
        self.submit(d)
        url = self.n8n.calls[0]["body"]["download_url"]
        self.assertEqual(http("GET", url.split("?")[0] + "?t=bad.token")[0], 404)
        self.assertEqual(http("GET", url.split("?")[0])[0], 404)
        d2, _ = self.make(link_ttl_s=-1)
        self.submit(d2, thread="other")
        self.assertEqual(http("GET", self.n8n.calls[-1]["body"]["download_url"])[0], 404)

    def test_callback_needs_the_secret_and_a_final_status_deletes_the_package(self):
        d, srv = self.make()
        rec = self.submit(d)
        rid, base = rec["request_id"], d.public_url
        body = json.dumps({"request_id": rid, "status": "sent"}).encode()
        self.assertEqual(http("POST", base + "/callback", body, {"Content-Length": str(len(body))})[0], 401)
        self.assertEqual(http("POST", base + "/callback", body, {"X-FundPilot-Secret": "wrong"})[0], 401)
        self.assertEqual(d.status(rid)["status"], "queued")
        code, _ = http("POST", base + "/callback", body, {"X-FundPilot-Secret": SECRET, "Content-Type": "application/json"})
        self.assertEqual(code, 200)
        self.assertEqual(d.status(rid)["status"], "sent")
        self.assertFalse(d._file(rid).exists())
        self.assertEqual(http("GET", self.n8n.calls[0]["body"]["download_url"])[0], 404)         # gone after the final status
        self.assertEqual(http("POST", base + "/callback", body, {"X-FundPilot-Secret": SECRET})[0], 409)   # no second report

    def test_rejections_are_clean_http_answers_even_with_a_body_that_is_not_read_by_the_handler(self):
        """Regression (Windows WinError 10053): the server must read the body before answering 401/404/413."""
        d, srv = self.make()
        body = json.dumps({"request_id": "x", "status": "sent", "detail": "y" * 5000}).encode()
        self.assertEqual(http("POST", d.public_url + "/callback", body, {"X-FundPilot-Secret": "wrong"})[0], 401)
        self.assertEqual(http("POST", d.public_url + "/elsewhere", body, {"X-FundPilot-Secret": SECRET})[0], 404)
        self.assertEqual(http("POST", d.public_url + "/callback", b"x" * 40000, {"X-FundPilot-Secret": SECRET})[0], 413)
        self.assertEqual(http("POST", d.public_url + "/callback", b"", {"X-FundPilot-Secret": SECRET})[0], 400)

    def test_callback_validation(self):
        d, srv = self.make()
        rid = self.submit(d)["request_id"]
        h = {"X-FundPilot-Secret": SECRET}
        self.assertEqual(http("POST", d.public_url + "/callback", json.dumps({"request_id": "nope", "status": "sent"}).encode(), h)[0], 404)
        self.assertEqual(http("POST", d.public_url + "/callback", json.dumps({"request_id": rid, "status": "weird"}).encode(), h)[0], 400)
        self.assertEqual(http("POST", d.public_url + "/callback", b"not json", h)[0], 400)
        http("POST", d.public_url + "/callback", json.dumps({"request_id": rid, "status": "retry", "detail": "quota"}).encode(), h)
        self.assertEqual(d.status(rid)["status"], "retry")
        self.assertTrue(d._file(rid).exists())                                                  # retry keeps the package
        http("POST", d.public_url + "/callback", json.dumps({"request_id": rid, "status": "failed", "detail": "x"}).encode(), h)
        self.assertEqual(d.status(rid)["status"], "failed")

    def test_same_packs_to_same_recipient_are_not_sent_twice(self):
        d, _ = self.make()
        first, second = self.submit(d), self.submit(d)
        self.assertEqual(len(self.n8n.calls), 1)
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["request_id"], second["request_id"])
        self.assertEqual(len(self.n8n.calls), 1)
        self.submit(d, recipient="other@bank.example.com")                                       # another recipient is a new delivery
        self.assertEqual(len(self.n8n.calls), 2)


class TestRefusals(Base):
    def test_never_without_approval_valid_address_or_verified_identity(self):
        d, _ = self.make()
        with self.assertRaises(DeliveryError):
            self.submit(d, approved=False)
        for bad in ("", "nobody", "a@b", "a b@c.com"):
            with self.assertRaises(DeliveryError):
                self.submit(d, recipient=bad)
        with self.assertRaises(DeliveryError):
            self.submit(d, program_ids=["unknown_program"])
        unverified = {k: dict(v, identity_verified=False) for k, v in self.packs.items()}
        with self.assertRaises(DeliveryError):
            self.submit(d, packs=unverified)
        self.assertEqual(self.n8n.calls, [])
        self.assertEqual(list(d.out_dir.glob("d_*.zip")), [])

    def test_disabled_delivery_refuses(self):
        d = Delivery(out_dir=self.tmp.name)
        self.assertFalse(d.enabled)
        with self.assertRaises(DeliveryError):
            self.submit(d)

    def test_webhook_without_secret_is_a_configuration_error(self):
        with self.assertRaises(DeliveryError):
            Delivery(webhook_url="http://x", secret="", out_dir=self.tmp.name)


class TestFallbackAndHousekeeping(Base):
    SMTP = smtp_mod.SMTPConfig("smtp.example.com", 587, "u", "p", "me@example.com")

    def test_n8n_down_without_smtp_fails_cleanly_and_leaves_no_file(self):
        d, _ = self.make(url="http://127.0.0.1:9/webhook/x")
        rec = self.submit(d)
        self.assertEqual(rec["status"], "failed")
        self.assertIn("unreachable", rec["detail"])
        self.assertEqual(list(d.out_dir.glob("d_*.zip")), [])

    def test_n8n_down_falls_back_to_smtp_exactly_once(self):
        d, _ = self.make(url="http://127.0.0.1:9/webhook/x", smtp=self.SMTP)
        with mock.patch.object(smtp_mod, "send") as send:
            rec = self.submit(d)
        self.assertEqual(rec["status"], "sent_smtp")
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args[0][1], TO)
        self.assertEqual(list(d.out_dir.glob("d_*.zip")), [])

    def test_n8n_error_status_also_falls_back_but_a_good_answer_does_not(self):
        self.n8n.code = 500
        d, _ = self.make(smtp=self.SMTP)
        with mock.patch.object(smtp_mod, "send") as send:
            self.assertEqual(self.submit(d)["status"], "sent_smtp")
        self.assertEqual(send.call_count, 1)
        self.n8n.code = 200
        with mock.patch.object(smtp_mod, "send") as send:
            self.assertEqual(self.submit(d, thread="another")["status"], "queued")
        send.assert_not_called()

    def test_fallback_can_be_switched_off(self):
        d, _ = self.make(url="http://127.0.0.1:9/webhook/x", smtp=self.SMTP, fallback_smtp=False)
        with mock.patch.object(smtp_mod, "send") as send:
            self.assertEqual(self.submit(d)["status"], "failed")
        send.assert_not_called()

    def test_smtp_only_mode_and_smtp_failure(self):
        d, _ = self.make(url=None, smtp=self.SMTP)
        with mock.patch.object(smtp_mod, "send", side_effect=OSError("down")):
            rec = self.submit(d)
        self.assertEqual(rec["status"], "failed")
        self.assertNotIn("down", json.dumps(rec))                                                # no raw error text kept

    def test_request_that_n8n_never_answers_becomes_unknown_and_its_file_is_deleted(self):
        d, _ = self.make(stale_s=-1)
        rid = self.submit(d)["request_id"]
        self.assertTrue(d._file(rid).exists())
        self.assertEqual(d.status(rid)["status"], "unknown")
        self.assertFalse(d._file(rid).exists())

    def test_event_log_has_no_personal_data_and_survives_a_restart(self):
        d, _ = self.make()
        rid = self.submit(d)["request_id"]
        text = (d.out_dir / "requests.jsonl").read_text(encoding="utf-8")
        for pii in ("BENNANI", "YOUSSEF", "AB123456", TO, "advisor@"):
            self.assertNotIn(pii, text)
        self.assertIn("bank.example.com", text)
        d2 = Delivery(webhook_url=self.n8n.url, secret=SECRET, out_dir=self.tmp.name)
        self.assertEqual(d2.status(rid)["status"], "queued")
        self.assertTrue(self.submit(d2).get("duplicate"))                                       # idempotency survives too


class TestGraphApproval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.n8n = FakeN8n()

    @classmethod
    def tearDownClass(cls):
        cls.n8n.close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.n8n.calls.clear()
        self.d = Delivery(webhook_url=self.n8n.url, secret=SECRET, out_dir=self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def ready(self, delivery="default", identity=IDENT):
        d = self.d if delivery == "default" else delivery
        a = Assistant(Deps(kb=KB, retriever=RETR, llm=LLM(), today=TODAY, delivery=d))
        run(a, "t", SMALL_SARL + ["enough"], identity)
        return a

    def txt(self, out):
        return "\n".join(m["text"] for m in out if m["role"] == "assistant")

    def test_parse_send(self):
        packs = {"intelaka": {}, "damane_express": {}}
        m = lambda t: ["damane_express"] if "damane" in t.lower() else []
        self.assertEqual(tools.parse_send("send to a@b.com", packs, m), ("a@b.com", ["intelaka", "damane_express"]))
        self.assertEqual(tools.parse_send("email the Damane Express pack to a.b@c.org", packs, m), ("a.b@c.org", ["damane_express"]))
        self.assertIsNone(tools.parse_send("my email is a@b.com", packs, m))
        self.assertIsNone(tools.parse_send("send it please", packs, m))

    def test_nothing_is_sent_until_the_user_says_yes(self):
        a = self.ready()
        confirm(a)
        out = a.send("t", f"send to {TO}")
        self.assertIn("Reply 'yes'", self.txt(out))
        self.assertIn("never contains an image", self.txt(out))
        self.assertEqual(self.n8n.calls, [])
        out = a.send("t", "no thanks")
        self.assertIn("Nothing was sent", self.txt(out).replace("nothing was sent", "Nothing was sent"))
        self.assertEqual(self.n8n.calls, [])
        self.assertEqual(a.state("t")["pending_delivery"], {})
        a.send("t", f"send to {TO}")
        out = a.send("t", "yes")
        self.assertEqual(len(self.n8n.calls), 1)
        self.assertIn("in progress", self.txt(out))
        self.assertEqual(a.deliveries("t")[0]["status"], "queued")
        a.send("t", f"send to {TO}")
        out = a.send("t", "yes")
        self.assertEqual(len(self.n8n.calls), 1)
        self.assertIn("already sent", self.txt(out))

    def test_no_pack_no_delivery_no_identity(self):
        a = self.ready()
        self.assertIn("No pack is ready", self.txt(a.send("t", f"send to {TO}")))
        b = self.ready(delivery=None)
        confirm(b)
        self.assertIn("not set up", self.txt(b.send("t", f"send to {TO}")))
        c = self.ready(identity=UNVERIFIED)
        confirm(c)
        self.assertEqual(c.state("t").get("packs", {}), {})
        self.assertEqual(self.n8n.calls, [])

    def test_unreachable_n8n_is_reported_honestly(self):
        d = Delivery(webhook_url="http://127.0.0.1:9/x", secret=SECRET, out_dir=self.tmp.name)
        a = self.ready(delivery=d)
        confirm(a)
        a.send("t", f"send to {TO}")
        out = a.send("t", "yes")
        self.assertIn("Nothing left your machine", self.txt(out))

    def test_finish_message_offers_sending_only_when_configured(self):
        a = self.ready()
        out = confirm(a)
        self.assertIn("send to you@example.com", self.txt(out))
        b = self.ready(delivery=None)
        self.assertNotIn("send to you@example.com", self.txt(confirm(b)))


if __name__ == "__main__":
    unittest.main()