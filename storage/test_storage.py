"""Offline tests: local vault, S3 (moto, no AWS account), consent, retention, phone handoff over real HTTP.
Run:  python -m unittest storage.test_storage -v"""
import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from storage import ConsentError, LocalStore, S3Store, StoreError, Vault, new_session_id
from storage.base import NotFound, image_type, session_key
from storage.handoff import Handoff


def jpeg(w=64, h=40):
    return cv2.imencode(".jpg", np.full((h, w, 3), 120, np.uint8))[1].tobytes()


class TestLocal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = LocalStore(Path(self.tmp.name) / "v", "http://x")
        self.sid = new_session_id()

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip_and_encrypted_on_disk(self):
        key = session_key(self.sid, "front")
        data = jpeg()
        self.store.put(key, data, "image/jpeg")
        self.assertEqual(self.store.get(key), data)
        self.assertTrue(self.store.encrypted)
        self.assertNotEqual((self.store.root / key).read_bytes(), data)
        self.assertEqual(self.store.list("sessions/"), [key])

    def test_missing_and_delete(self):
        key = session_key(self.sid, "back")
        with self.assertRaises(NotFound):
            self.store.get(key)
        self.store.put(key, jpeg())
        self.store.delete(key)
        self.assertFalse(self.store.exists(key))

    def test_keys_are_validated(self):
        for bad in ("../../etc/passwd", "sessions/short/front", f"sessions/{self.sid}/other", ""):
            with self.assertRaises(StoreError):
                self.store.put(bad, b"x")
        with self.assertRaises(StoreError):
            session_key("../x")

    def test_purge_expired_only_removes_old_files(self):
        old, new = session_key(self.sid, "front"), session_key(new_session_id(), "front")
        self.store.put(old, jpeg())
        self.store.put(new, jpeg())
        past = time.time() - 4000
        os.utime(self.store.root / old, (past, past))
        self.assertEqual(self.store.purge_expired(1800), 1)
        self.assertEqual(self.store.list("sessions/"), [new])

    def test_upload_token(self):
        key = session_key(self.sid, "selfie")
        up = self.store.presigned_upload(key, ttl_s=60)
        token = up["url"].rsplit("/", 1)[1]
        self.assertEqual(self.store.accept_upload(token, jpeg()), key)
        with self.assertRaises(StoreError):
            self.store.accept_upload(token, b"not an image")
        tampered = token[:-1] + ("1" if token[-1] == "0" else "0")                 # always another character, still a valid one
        self.assertNotEqual(tampered, token)
        with self.assertRaises(StoreError):
            self.store.accept_upload(tampered, jpeg())
        expired = self.store.presigned_upload(key, ttl_s=-1)["url"].rsplit("/", 1)[1]
        with self.assertRaises(StoreError):
            self.store.accept_upload(expired, jpeg())
        small = self.store.presigned_upload(key, max_bytes=10)["url"].rsplit("/", 1)[1]
        with self.assertRaises(StoreError):
            self.store.accept_upload(small, jpeg())

    def test_image_type_uses_the_bytes_not_the_claim(self):
        self.assertEqual(image_type(jpeg()), "image/jpeg")
        self.assertIsNone(image_type(b"<html>"))


class TestVault(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Vault(LocalStore(Path(self.tmp.name) / "v"), 1800, Path(self.tmp.name) / "audit.jsonl")
        self.sid = new_session_id()

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_consent_no_storage_no_reading(self):
        with self.assertRaises(ConsentError):
            self.vault.put_image(self.sid, "front", jpeg())
        self.vault.record_consent(self.sid)
        self.vault.put_image(self.sid, "front", jpeg())
        self.vault._consents.clear()
        with self.assertRaises(ConsentError):
            self.vault.get_image(self.sid, "front")

    def test_consent_validation(self):
        with self.assertRaises(ConsentError):
            self.vault.record_consent(self.sid, ())      # identity_check is required
        with self.assertRaises(ConsentError):
            self.vault.record_consent(self.sid, ("identity_check", "ads"))
        with self.assertRaises(ConsentError):                                    # the Gemini reading of the card no longer exists
            self.vault.record_consent(self.sid, ("identity_check", "gemini_crop_fallback"))
        self.assertFalse(self.vault.has_consent(self.sid))
        self.vault.record_consent(self.sid)
        self.assertTrue(self.vault.has_consent(self.sid))
        self.assertFalse(self.vault.has_consent(self.sid, "gemini_crop_fallback"))
        self.assertNotIn("gemini", self.vault.consent_text().lower())

    def test_get_image_decodes_and_purge_deletes(self):
        self.vault.record_consent(self.sid)
        self.vault.put_image(self.sid, "front", jpeg(64, 40))
        self.vault.put_image(self.sid, "back", jpeg())
        self.assertEqual(self.vault.get_image(self.sid, "front").shape[:2], (40, 64))
        self.assertEqual(self.vault.received(self.sid), ["front", "back"])
        self.assertEqual(self.vault.purge_session(self.sid), 2)
        self.assertEqual(self.vault.received(self.sid), [])

    def test_withdraw_deletes_and_revokes(self):
        self.vault.record_consent(self.sid)
        self.vault.put_image(self.sid, "front", jpeg())
        self.assertEqual(self.vault.withdraw(self.sid), 1)
        with self.assertRaises(ConsentError):
            self.vault.put_image(self.sid, "front", jpeg())

    def test_rejects_non_images_and_audit_has_no_personal_data(self):
        self.vault.record_consent(self.sid)
        with self.assertRaises(StoreError):
            self.vault.put_image(self.sid, "front", b"hello")
        self.vault.put_image(self.sid, "front", jpeg())
        self.vault.purge_session(self.sid)
        rows = [json.loads(l) for l in (Path(self.tmp.name) / "audit.jsonl").read_text().splitlines()]
        self.assertEqual([r["event"] for r in rows], ["consent", "stored", "deleted"])
        self.assertTrue(all(set(r) <= {"t", "event", "session", "purposes", "version", "slot", "bytes",
                                       "reason", "objects"} for r in rows))


class TestS3(unittest.TestCase):
    def setUp(self):
        from moto import mock_aws
        os.environ.update(AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="x", AWS_DEFAULT_REGION="eu-west-3")
        self.m = mock_aws()
        self.m.start()
        import boto3
        self.client = boto3.client("s3", region_name="eu-west-3")
        self.client.create_bucket(Bucket="fp-test", CreateBucketConfiguration={"LocationConstraint": "eu-west-3"})
        self.store = S3Store("fp-test", client=self.client)
        self.sid = new_session_id()

    def tearDown(self):
        self.m.stop()

    def test_roundtrip_is_encrypted_and_deletable(self):
        key = session_key(self.sid, "front")
        self.store.put(key, jpeg(), "image/jpeg")
        head = self.client.head_object(Bucket="fp-test", Key=key)
        self.assertEqual(head["ServerSideEncryption"], "AES256")
        self.assertEqual(self.store.get(key), jpeg())
        self.assertTrue(self.store.exists(key))
        self.assertEqual(self.store.delete_prefix(session_key(self.sid)), 1)
        self.assertFalse(self.store.exists(key))
        with self.assertRaises(NotFound):
            self.store.get(key)

    def test_presigned_post_limits_size_and_type(self):
        key = session_key(self.sid, "back")
        up = self.store.presigned_upload(key, ttl_s=300, max_bytes=1000)
        self.assertEqual(up["fields"]["key"], key)
        self.assertEqual(up["fields"]["Content-Type"], "image/jpeg")
        import base64
        policy = json.loads(base64.b64decode(up["fields"]["policy"]))
        self.assertIn(["content-length-range", 1, 1000], policy["conditions"])

    def test_purge_expired_uses_the_age(self):
        self.store.put(session_key(self.sid, "front"), jpeg())
        self.assertEqual(self.store.purge_expired(3600), 0)
        self.assertEqual(self.store.purge_expired(-1), 1)


class TestHandoff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.vault = Vault(LocalStore(t / "v", "http://127.0.0.1:0"), 1800, t / "audit.jsonl")
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        self.h = Handoff(self.vault, "127.0.0.1", port, "127.0.0.1", t / "v" / ".h.key")
        self.vault.store.upload_base_url = f"http://127.0.0.1:{port}"
        self.h.start()
        self.base = f"http://127.0.0.1:{port}"
        self.sid = new_session_id()

    def tearDown(self):
        self.h.stop()
        self.tmp.cleanup()

    def get(self, path):
        return json.loads(urllib.request.urlopen(self.base + path).read())

    def test_link_needs_consent(self):
        with self.assertRaises(ConsentError):
            self.h.create_link(self.sid)

    def test_phone_flow_end_to_end(self):
        self.vault.record_consent(self.sid)
        link = self.h.create_link(self.sid)
        token = link.rsplit("/", 1)[1]
        page = urllib.request.urlopen(link).read().decode()
        self.assertIn("capture=", page)
        slots = self.get(f"/api/slots/{token}")
        self.assertEqual(slots["order"], ["front", "back", "selfie"])
        for slot in ("front", "selfie"):
            req = urllib.request.Request(slots["slots"][slot]["url"], data=jpeg(), method="POST",
                                         headers={"Content-Type": "image/jpeg"})
            self.assertEqual(json.loads(urllib.request.urlopen(req).read()), {"ok": True})
        self.assertEqual(self.get(f"/api/status/{token}")["received"], ["front", "selfie"])
        self.assertEqual(self.vault.get_image(self.sid, "selfie").shape[:2], (40, 64))

    def test_bad_inputs_are_refused(self):
        self.vault.record_consent(self.sid)
        token = self.h.create_link(self.sid).rsplit("/", 1)[1]
        up = self.get(f"/api/slots/{token}")["slots"]["front"]["url"]
        for body in (b"<script>", b""):
            req = urllib.request.Request(up, data=body, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as c:
                urllib.request.urlopen(req)
            self.assertEqual(c.exception.code, 403)
        for path in ("/api/slots/garbage.token", "/c/x.y", "/nothing"):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(self.base + path)
        expired = self.h._sign({"s": self.sid, "e": int(time.time()) - 5})
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{self.base}/api/slots/{expired}")

    def test_withdrawn_consent_stops_the_link(self):
        self.vault.record_consent(self.sid)
        token = self.h.create_link(self.sid).rsplit("/", 1)[1]
        self.vault.withdraw(self.sid)
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(f"{self.base}/api/slots/{token}")

    def test_s3_mode_returns_presigned_posts_instead_of_local_urls(self):
        from moto import mock_aws
        os.environ.update(AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="x")
        with mock_aws():
            import boto3
            c = boto3.client("s3", region_name="eu-west-3")
            c.create_bucket(Bucket="fp-test", CreateBucketConfiguration={"LocationConstraint": "eu-west-3"})
            h = Handoff(Vault(S3Store("fp-test", client=c), 1800, Path(self.tmp.name) / "a2.jsonl"), "127.0.0.1", 0,
                        "127.0.0.1", Path(self.tmp.name) / "k2")
            h.vault.record_consent(self.sid)
            token = h.create_link(self.sid).rsplit("/", 1)[1]
            front = h.slots_for(token)["slots"]["front"]
            self.assertIn("policy", front["fields"])
            self.assertEqual(front["fields"]["key"], session_key(self.sid, "front"))


class TestMemoryStore(unittest.TestCase):
    """The app's default: same rules as the folder, no file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from unittest import mock
        p = mock.patch.dict(os.environ, {"FUNDPILOT_VAULT_DIR": self.tmp.name + "/v", "FUNDPILOT_STORE": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_the_default_vault_keeps_images_in_memory_only(self):
        import storage
        v = storage.get_vault()
        v.audit_path = Path(self.tmp.name) / "audit.jsonl"
        sid = new_session_id()
        v.record_consent(sid)
        up = v.store.presigned_upload(session_key(sid, "front"))["url"].rsplit("/", 1)[1]
        v.store.accept_upload(up, jpeg())
        v.put_image(sid, "back", jpeg())
        self.assertEqual(v.received(sid), ["front", "back"])
        self.assertEqual(v.get_image_bytes(sid, "front"), jpeg())
        self.assertEqual([p.name for p in Path(self.tmp.name).rglob("*")], ["audit.jsonl"])
        self.assertEqual(v.withdraw(sid), 2)
        self.assertEqual(v.store.list(), [])

    def test_images_expire_by_themselves(self):
        from storage.memory import MemoryStore
        s, key = MemoryStore(max_age_s=-1), session_key(new_session_id(), "front")
        s.put(key, jpeg())
        self.assertFalse(s.exists(key))

    def test_old_photos_left_on_disk_are_still_purged(self):
        import storage
        old, key = LocalStore(self.tmp.name + "/v"), session_key(new_session_id(), "front")
        old.put(key, jpeg())
        storage.get_vault(max_age_s=3600)
        self.assertTrue(old.exists(key))
        os.utime(old._path(key), (1, 1))
        storage.get_vault(max_age_s=3600)
        self.assertFalse(old.exists(key))


class TestPhoneScript(unittest.TestCase):
    def test_every_quoted_text_of_the_page_is_closed(self):
        """An apostrophe that loses its backslash stops the whole script: outside its quoted texts, the script has no accented letter and no stray quote."""
        import re
        from storage.handoff import PAGE
        js = re.sub(r"(?m)^\s*//.*$", "", re.search(r"<script>(.*)</script>", PAGE, re.S)[1])
        rest = re.sub(r"'(?:\\.|[^'\\\n])*'", "S", js)
        self.assertNotIn("'", rest)
        self.assertRegex(rest, r"\A[\x00-\x7f]*\Z")


class TestPhoneNetwork(unittest.TestCase):
    def test_wifi_beats_virtual_adapters(self):
        from storage import net
        rank = lambda ip, name: net._score(ip, name)
        self.assertGreater(rank("192.168.1.23", "Wi-Fi"), rank("172.26.64.1", "vEthernet (WSL)"))
        self.assertGreater(rank("192.168.1.23", "Wi-Fi"), rank("192.168.65.3", "vEthernet (Docker)"))
        self.assertGreater(rank("192.168.1.23", ""), rank("192.168.56.1", "VirtualBox Host-Only"))
        self.assertGreater(rank("192.168.137.1", "Local Area Connection* 2"), rank("10.8.0.2", "OpenVPN TAP"))     # mobile hotspot

    def test_loopback_and_link_local_are_never_offered(self):
        from storage import net
        self.assertFalse(net._ok("127.0.0.1"))
        self.assertFalse(net._ok("169.254.10.2"))
        self.assertFalse(net._ok("8.8.8.8"))
        self.assertTrue(net._ok("192.168.0.12"))

    def test_the_address_can_be_forced(self):
        from storage import net
        os.environ["FUNDPILOT_HANDOFF_HOST"] = "192.168.9.9"
        try:
            self.assertEqual(net.best_ip(), "192.168.9.9")
        finally:
            del os.environ["FUNDPILOT_HANDOFF_HOST"]


class TestPhoneServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.vault = Vault(LocalStore(t / "v"), 1800, t / "audit.jsonl")       # no upload base url: links are relative
        self.h = Handoff(self.vault, "127.0.0.1", 0, "127.0.0.1", t / "v" / ".h.key").start()
        self.sid = new_session_id()

    def tearDown(self):
        self.h.stop()
        self.tmp.cleanup()

    def open_link(self, page, ttl_s=600):
        """-> (code, type, body) of the link itself, then of /api/slots for the same token."""
        self.vault.record_consent(self.sid)
        h = Handoff(self.vault, "127.0.0.1", 0, "127.0.0.1", Path(self.tmp.name) / "v" / ".h.key", page=page).start()
        self.addCleanup(h.stop)
        link, got = h.create_link(self.sid, ttl_s), []
        for url in (link, link.replace("/c/", "/api/slots/")):
            try:
                r = urllib.request.urlopen(url)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                got.append((r.status, r.headers["Content-Type"], r.read()))
        return got

    def test_a_given_page_is_served_for_a_valid_link(self):
        page, slots = self.open_link("<h1>Nouvelle page é</h1>")
        self.assertEqual(page, (200, "text/html; charset=utf-8", "<h1>Nouvelle page é</h1>".encode()))
        self.assertEqual(slots[:2], (200, "application/json"))
        self.assertEqual(json.loads(slots[2])["order"], ["front", "back", "selfie"])

    def test_a_given_page_is_served_with_a_403_for_an_expired_link(self):
        page, slots = self.open_link("<h1>Nouvelle page</h1>", ttl_s=-5)
        self.assertEqual(page, (403, "text/html; charset=utf-8", b"<h1>Nouvelle page</h1>"))
        self.assertEqual(slots, (403, "application/json", b'{"error": "link expired"}'))

    def test_without_a_page_nothing_changes(self):
        from storage.handoff import PAGE
        self.assertEqual(self.open_link(None)[0], (200, "text/html; charset=utf-8", PAGE.encode()))
        self.assertEqual(self.open_link(None, ttl_s=-5)[0], (403, "application/json", b'{"error": "link expired"}'))

    def test_ping_page_needs_no_token(self):
        page = urllib.request.urlopen(f"http://127.0.0.1:{self.h.port}/ping").read().decode()
        self.assertIn("Connecté", page)
        self.assertIn("--majorelle: #5B45D6", page)                       # les couleurs et les polices de l'interface, dans la page même
        self.assertEqual(page.count("url(data:font/woff2;base64,"), 3)
        self.assertNotRegex(page, r"https?://|url\(\.|system-ui")

    def test_a_page_not_built_is_said_with_a_503_and_keeps_no_phone(self):
        from storage.pages import NOT_BUILT
        self.assertEqual(self.open_link(NOT_BUILT)[0], (503, "text/html; charset=utf-8", NOT_BUILT.encode()))
        self.assertNotIn("<script", NOT_BUILT)
        self.assertNotIn("capture=", NOT_BUILT)

    def test_a_busy_port_moves_to_the_next_one(self):
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(); busy = s.getsockname()[1]
        try:
            h2 = Handoff(self.vault, "127.0.0.1", busy, "127.0.0.1", Path(self.tmp.name) / "v" / ".h2.key").start()
            try:
                self.assertNotEqual(h2.port, busy)
                self.assertIn(str(h2.port), h2.base_url())
            finally:
                h2.stop()
        finally:
            s.close()

    def test_upload_links_are_relative_for_the_local_vault(self):
        self.vault.record_consent(self.sid)
        token = self.h.create_link(self.sid).rsplit("/", 1)[1]
        slots = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.h.port}/api/slots/{token}").read())
        self.assertTrue(slots["slots"]["front"]["url"].startswith("/upload/"))

    def test_the_link_uses_the_chosen_address(self):
        self.vault.record_consent(self.sid)
        self.h.public_host = "192.168.1.50"
        self.assertTrue(self.h.create_link(self.sid).startswith(f"http://192.168.1.50:{self.h.port}/c/"))


try:
    from playwright.sync_api import sync_playwright
except ImportError:                                                     # pragma: no cover
    sync_playwright = None


@unittest.skipIf(sync_playwright is None, "playwright is not installed")
class TestPhonePageInABrowser(unittest.TestCase):
    """The real phone page in a real browser (phone-sized screen): take the photos, see them arrive in the vault."""

    @classmethod
    def setUpClass(cls):
        import cv2, numpy as np
        ok, buf = cv2.imencode(".jpg", (np.random.rand(900, 1400, 3) * 255).astype("uint8"))
        cls.jpeg = buf.tobytes()
        cls.pw = sync_playwright().start()
        cls.browser = None
        for kw in ({"channel": "msedge"}, {"channel": "chrome"}, {"executable_path": os.environ.get("PORTAL_BROWSER", "/usr/bin/google-chrome")}):
            try:
                cls.browser = cls.pw.chromium.launch(**kw)
                break
            except Exception:
                continue
        if cls.browser is None:
            cls.pw.stop()
            raise unittest.SkipTest("no Chromium-based browser")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.vault = Vault(LocalStore(t / "v"), 1800, t / "audit.jsonl")
        self.h = Handoff(self.vault, "127.0.0.1", 0, "127.0.0.1", t / "v" / ".h.key").start()
        self.sid = new_session_id()
        self.vault.record_consent(self.sid)
        self.link = self.h.create_link(self.sid)
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True)
        self.page = self.ctx.new_page()

    def tearDown(self):
        self.ctx.close()
        self.h.stop()
        self.tmp.cleanup()

    def wait_received(self, n, secs=10):
        import time
        t0 = time.time()
        while time.time() - t0 < secs:
            if len(self.vault.received(self.sid)) >= n:
                return True
            time.sleep(0.2)
        return False

    def test_three_photos_arrive_and_the_page_says_so(self):
        p = self.page
        p.goto(self.link)
        p.wait_for_selector("input[type=file]")
        inputs = p.locator("input[type=file]")
        self.assertEqual(inputs.count(), 3)
        self.assertEqual(inputs.nth(2).get_attribute("capture"), "user")                 # the selfie opens the front camera
        for i, name in enumerate(("front.jpg", "back.jpg", "selfie.jpg")):
            inputs.nth(i).set_input_files(files=[{"name": name, "mimeType": "image/jpeg", "buffer": self.jpeg}])
        self.assertTrue(self.wait_received(3), self.vault.received(self.sid))
        p.wait_for_function("document.getElementById('banner').textContent.includes('Toutes les photos sont reçues')", timeout=8000)
        self.assertEqual(sorted(self.vault.received(self.sid)), ["back", "front", "selfie"])
        self.assertEqual(self.vault.get_image_bytes(self.sid, "front")[:3], b"\xff\xd8\xff")

    def test_the_card_alone_is_enough_and_the_page_says_the_selfie_is_optional(self):
        p = self.page
        p.goto(self.link)
        p.wait_for_selector("input[type=file]")
        for i, name in enumerate(("front.jpg", "back.jpg")):
            p.locator("input[type=file]").nth(i).set_input_files(files=[{"name": name, "mimeType": "image/jpeg", "buffer": self.jpeg}])
        self.assertTrue(self.wait_received(2))
        p.wait_for_function("document.getElementById('banner').textContent.includes('Le selfie est facultatif')", timeout=8000)

    def test_a_file_the_phone_cannot_decode_is_sent_as_it_is_and_refused_politely(self):
        p = self.page
        p.goto(self.link)
        p.wait_for_selector("input[type=file]")
        p.locator("input[type=file]").nth(0).set_input_files(files=[{"name": "x.heic", "mimeType": "image/heic", "buffer": b"not an image at all"}])
        p.wait_for_function("document.querySelector('.slot .err') !== null", timeout=8000)
        self.assertIn("not an image", p.inner_text(".slot .err"))
        self.assertEqual(self.vault.received(self.sid), [])

    def test_an_expired_link_says_so(self):
        link = self.h.create_link(self.sid, ttl_s=-5)
        self.page.goto(link)
        self.assertIn("expired", self.page.inner_text("body").lower())

    def test_retake_replaces_the_photo(self):
        p = self.page
        p.goto(self.link)
        p.wait_for_selector("input[type=file]")
        inp = p.locator("input[type=file]").nth(0)
        inp.set_input_files(files=[{"name": "a.jpg", "mimeType": "image/jpeg", "buffer": self.jpeg}])
        self.assertTrue(self.wait_received(1))
        inp.set_input_files(files=[{"name": "b.jpg", "mimeType": "image/jpeg", "buffer": self.jpeg + b"0"}])
        p.wait_for_function("document.querySelector('.slot .ok') !== null", timeout=8000)
        self.assertEqual(self.vault.received(self.sid), ["front"])


if __name__ == "__main__":
    unittest.main()