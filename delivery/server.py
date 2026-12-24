"""The small HTTP server n8n talks to: it serves the ZIP behind a signed link and receives the status callback.

    GET  /health
    GET  /package/<request_id>?t=<signed token>          -> the ZIP (token expires; refused once the request is final)
    POST /callback   header X-FundPilot-Secret           -> {"request_id", "status": "sent|failed|retry", "detail"}

It listens on 127.0.0.1 by default. If n8n runs in Docker, set FUNDPILOT_DELIVERY_HOST=0.0.0.0 and use
http://host.docker.internal:8766 as FUNDPILOT_DELIVERY_PUBLIC_URL (and keep the port closed to your network)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MAX_BODY = 16 * 1024


class DeliveryServer:
    def __init__(self, delivery, host="127.0.0.1", port=8766):
        self.delivery, self.host, self.port = delivery, host, port
        self.httpd = None

    def _handler(self):
        d = self.delivery

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype="application/json", headers=None):
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode()
                elif isinstance(body, str):
                    body = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urlparse(self.path)
                if u.path == "/health":
                    return self._send(200, {"ok": True})
                parts = u.path.strip("/").split("/")
                if len(parts) == 2 and parts[0] == "package":
                    token = (parse_qs(u.query).get("t") or [""])[0]
                    data = d.package_bytes(parts[1], token)
                    if data is None:
                        return self._send(404, {"error": "not found or expired"})
                    return self._send(200, data, "application/zip",
                                      {"Content-Disposition": 'attachment; filename="fundpilot_pack.zip"'})
                self._send(404, {"error": "not found"})

            def _body(self):
                """Read the whole request body BEFORE answering: closing a socket with unread data makes Windows reset the
                connection (WinError 10053) so the caller would see an error instead of our 401/400."""
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return None, 400
                if n < 0:
                    return None, 400
                if n > MAX_BODY:                                    # refuse, but still read (and drop) what was sent, up to 1 MB
                    left = min(n, 1 << 20)
                    while left > 0:
                        chunk = self.rfile.read(min(65536, left))
                        if not chunk:
                            break
                        left -= len(chunk)
                    return None, 413
                return (self.rfile.read(n) if n else b""), 200

            def do_POST(self):
                raw, code = self._body()
                if urlparse(self.path).path != "/callback":
                    return self._send(404, {"error": "not found"})
                if code != 200:
                    return self._send(code, {"error": "bad body"})
                if not d.secret_ok(self.headers.get("X-FundPilot-Secret")):
                    return self._send(401, {"error": "bad secret"})
                try:
                    payload = json.loads(raw)
                    if not isinstance(payload, dict):
                        raise ValueError
                except ValueError:
                    return self._send(400, {"error": "bad body"})
                code, out = d.handle_callback(payload)
                self._send(code, {"ok": True, "status": out["status"]} if code == 200 else {"error": out})

        return H

    def start(self):
        self.httpd = ThreadingHTTPServer((self.host, self.port), self._handler())
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()