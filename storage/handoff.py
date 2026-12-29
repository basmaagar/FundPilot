"""Phone handoff: the desktop shows a QR code, the phone opens a small page, takes the photos and
uploads each one with a short-lived presigned link (straight to S3, or to this server for the local
vault). The desktop app sees the images arrive in the vault and continues.

Plain HTTP on the local network is enough: the page uses the phone's own camera app through
<input type="file" capture>, which needs no HTTPS (unlike getUserMedia). Run the server only on a
network you trust.

This is the only server of FundPilot that listens on the network (0.0.0.0), and only while a link is alive. A link is random, signed,
short (`ttl_s`) and for one use: the first phone that opens it keeps it, any other one is refused, and it dies as soon as the computer has
taken the photos, a new link is made or the consent is withdrawn. Wrong tokens and uploads are counted and capped; Host and Origin are checked.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

from .base import MAX_IMAGE_BYTES, SLOTS, StoreError, session_key

MAX_WRONG, WRONG_WINDOW_S = 20, 600          # refused tokens per address before it is ignored, and for how long
GRACE_S = 120                                # the server goes on listening that long after the last link, to answer "expired"
MAX_UPLOADS = 15                             # per link: three photos, with a few retakes and retries


class TooMany(StoreError):
    pass

PAGE = r"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>FundPilot - photos</title>
<style>body{font-family:system-ui,sans-serif;margin:0;padding:16px;max-width:520px;margin:auto;color:#1a1a1a}
h1{font-size:1.25rem}.slot{border:1px solid #ccc;border-radius:12px;padding:14px;margin:12px 0}
.slot.done{border-color:#0a7a2f;background:#f1faf4}.slot b{display:block;margin-bottom:8px}input{width:100%;font-size:1rem}
.ok{color:#0a7a2f;font-weight:600}.err{color:#b00020}small{color:#555}
button{font-size:1rem;padding:10px 14px;border-radius:8px;border:1px solid #888;background:#fff;margin-top:8px}
#banner{position:sticky;top:0;background:#fff;padding:8px 0;font-weight:600}</style></head><body>
<h1>Envoyez vos photos à FundPilot</h1>
<p><small>Les photos vont uniquement dans votre propre session FundPilot. Elles sont supprimées juste après la vérification
d'identité (et automatiquement après un court délai). Posez la carte à plat sur une surface unie et sombre, avec une bonne lumière,
puis prenez la photo avec l'appareil du téléphone : elle part toute seule.</small></p>
<div id="banner"></div>
<div id="slots">Chargement...</div>
<script>
const token = location.pathname.split('/').pop();
const LABELS = {front:'1. Recto de la carte d\'identité', back:'2. Verso de la carte d\'identité', selfie:'3. Votre selfie (facultatif)'};
const CAPTURE = {front:'environment', back:'environment', selfie:'user'};
const boxes = {};
async function shrink(file){
  // a smaller JPEG uploads faster on weak Wi-Fi; if the phone cannot decode the photo, the original is sent as it is
  try{
    const bmp = await createImageBitmap(file); const k = Math.min(1, 1800/Math.max(bmp.width,bmp.height));
    const c = document.createElement('canvas'); c.width = Math.round(bmp.width*k); c.height = Math.round(bmp.height*k);
    c.getContext('2d').drawImage(bmp,0,0,c.width,c.height);
    const blob = await new Promise(r => c.toBlob(r,'image/jpeg',0.92));
    if (blob && blob.size > 0) return blob;
  }catch(e){}
  return file;
}
async function post(up, slot, blob){
  if (Object.keys(up.fields).length){ const f = new FormData();
    for (const [k,v] of Object.entries(up.fields)) f.append(k,v); f.append('file', blob, slot+'.jpg');
    return fetch(up.url,{method:'POST',body:f});
  }
  return fetch(up.url,{method:'POST',body:blob,headers:{'Content-Type':'image/jpeg'}});
}
async function send(slot, up, file){
  const b = boxes[slot]; b.msg.className=''; b.msg.textContent='Préparation de la photo...';
  let blob = null;
  try{
    blob = await shrink(file);
    if (blob === file && Object.keys(up.fields).length) throw new Error('not an image');   // to S3, nothing would remove the metadata of an original photo
    for (let attempt=1; attempt<=3; attempt++){
      b.msg.textContent = attempt===1 ? 'Envoi en cours...' : 'Nouvel envoi ('+attempt+'/3)...';
      try{
        const resp = await post(up, slot, blob);
        if (resp.ok){ b.msg.className='ok'; b.msg.textContent='Reçue. Vous pouvez la reprendre si elle n\'est pas bonne.'; b.box.classList.add('done'); refresh(); return; }
        if (resp.status===403){ const j = await resp.json().catch(()=>({})); throw new Error(j.error || 'refused'); }
        throw new Error('HTTP '+resp.status);
      }catch(e){ if (attempt===3 || /expired|invalid|not an image|too large/.test(e.message)) throw e; await new Promise(r=>setTimeout(r,1200*attempt)); }
    }
  }catch(e){
    b.msg.className='err';
    b.msg.textContent = /expired|invalid/.test(e.message) ? 'Ce lien a expiré. Demandez un nouveau QR code à l\'ordinateur.'
      : 'Échec de l\'envoi ('+e.message+'). Vérifiez que le téléphone est toujours sur le même Wi-Fi, puis appuyez sur Réessayer.';
    b.retry.hidden = false; b.retry.onclick = () => { b.retry.hidden = true; send(slot, up, file); };
  }
}
async function refresh(){
  try{
    const r = await fetch('/api/status/'+token); if(!r.ok) return; const got = (await r.json()).received || [];
    const need = ['front','back'].filter(s => !got.includes(s));
    document.getElementById('banner').className = need.length ? '' : 'ok';
    document.getElementById('banner').textContent = need.length ? 'Encore nécessaire : ' + need.map(s => ({front:'recto', back:'verso'}[s])).join(', ')
      : (got.includes('selfie') ? 'Toutes les photos sont reçues. Vous pouvez retourner sur l\'ordinateur.' : 'Carte reçue. Le selfie est facultatif : prenez-le maintenant, ou retournez sur l\'ordinateur.');
    for (const s of got) if (boxes[s]) boxes[s].box.classList.add('done');
  }catch(e){}
}
(async()=>{
  const box = document.getElementById('slots');
  let r; try{ r = await fetch('/api/slots/'+token); }catch(e){ box.innerHTML='<p class="err">Le téléphone a perdu la connexion avec l\'ordinateur.</p>'; return; }
  if(!r.ok){box.innerHTML='<p class="err">Ce lien a expiré. Demandez un nouveau QR code à l\'ordinateur.</p>';return;}
  const data = await r.json(); box.innerHTML='';
  for (const slot of data.order){
    const d = document.createElement('div'); d.className='slot';
    d.innerHTML='<b>'+LABELS[slot]+'</b><input type="file" accept="image/*" capture="'+CAPTURE[slot]+'"><div></div><button type="button" hidden>Réessayer</button>';
    const inp = d.querySelector('input'), msg = d.querySelector('div'), retry = d.querySelector('button');
    boxes[slot] = {box:d, msg, retry};
    inp.onchange = () => inp.files[0] && send(slot, data.slots[slot], inp.files[0]);
    box.appendChild(d);
  }
  refresh(); setInterval(refresh, 3000);
})();
</script></body></html>"""

PING = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>FundPilot joignable</title></head><body style="font-family:system-ui,sans-serif;padding:24px;text-align:center">
<h1 style="color:#0a7a2f">&#10003; Connecté</h1><p>Ce téléphone peut joindre FundPilot sur l'ordinateur.<br>Retournez scanner le vrai QR code.</p></body></html>"""


def lan_ip():
    """Best guess of the computer's address on the Wi-Fi (see storage/net.py)."""
    from . import net
    return net.best_ip()


def qr_png(url):
    """PNG bytes of a QR code (needs the 'qrcode' package), or None if it is not installed."""
    try:
        import qrcode
    except ImportError:
        return None
    buf = BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return buf.getvalue()


class Handoff:
    """Signs phone links and serves the page. One instance per app (keep it in st.cache_resource)."""

    def __init__(self, vault, host="0.0.0.0", port=8765, public_host=None, secret_path="data/vault/.handoff.key", page=None):
        """page: HTML served instead of PAGE. It explains an expired link itself, so it is also sent (with the 403) when the link is refused."""
        self.page = page
        self.vault, self.host, self.port = vault, host, port
        self.public_host = public_host or lan_ip()
        self.requested_port = port
        path = Path(secret_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(secrets.token_bytes(32))
        self._secret = path.read_bytes()
        self._server, self._asleep = None, False
        self._links, self._wrong, self._last, self._lock = {}, {}, 0, threading.RLock()

    # ---- links
    def _sign(self, payload):
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        return body + "." + hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]

    def _verify(self, token, client=None):
        """The session of a live link. `client`: who asks (address, browser); the first one to come keeps the link."""
        try:
            body, sig = token.rsplit(".", 1)
            if not hmac.compare_digest(sig, hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]):
                raise ValueError
            p = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except Exception:
            raise StoreError("invalid link") from None
        if p["e"] < time.time():
            raise StoreError("link expired")
        session_key(p["s"])
        with self._lock:
            link = self._links.get(p.get("n"))
            if link is None or link["sid"] != p["s"]:          # used, replaced, or made before a restart of the app
                raise StoreError("link expired")
            self._bind(link, client)
        return p["s"]

    @staticmethod
    def _bind(link, client):
        if client is None:
            return
        if link["client"] is None:
            link["client"] = client
        elif link["client"] != client:
            raise StoreError("link expired (already used by another phone)")

    def _upload_link(self, sid, client):
        """A signed upload address is worth nothing without the live link it came from; each try is counted."""
        with self._lock:
            link = next((l for l in self._links.values() if l["sid"] == sid and l["exp"] >= time.time()), None)
            if link is None:
                raise StoreError("upload link expired")
            self._bind(link, client)
            link["uploads"] += 1
            if link["uploads"] > MAX_UPLOADS:
                raise TooMany("too many uploads, link expired")

    def revoke(self, session_id):
        """The photos were taken, or the consent withdrawn: the links of this session are worth nothing any more."""
        with self._lock:
            for n in [n for n, l in self._links.items() if l["sid"] == session_id]:
                del self._links[n]
                self._last = time.time()

    def stop_if_idle(self):
        """Stops listening on the network once no link has been alive for GRACE_S."""
        with self._lock:
            now = time.time()
            for n in [n for n, l in self._links.items() if l["exp"] < now]:
                del self._links[n]
            if self._links or not self._server or now < self._last + GRACE_S:
                return False
            self._asleep = True                                 # the next link wakes it up, on the same port
            self.stop()
        return True

    def _blocked(self, ip):
        with self._lock:
            now = time.time()
            self._wrong = {k: v for k, v in self._wrong.items() if now - v[1] < WRONG_WINDOW_S}
            return self._wrong.get(ip, (0, 0))[0] >= MAX_WRONG

    def _note_wrong(self, ip):
        with self._lock:
            self._wrong[ip] = (self._wrong.get(ip, (0, 0))[0] + 1, time.time())

    def create_link(self, session_id, ttl_s=600):
        """URL for the QR code. Needs the session's consent (nothing is uploaded without it)."""
        if not self.vault.has_consent(session_id):
            from .vault import ConsentError
            raise ConsentError("record the consent before creating a phone link")
        self.vault.audit("handoff_link", session_id, ttl_s=ttl_s)
        nonce, exp = secrets.token_urlsafe(16), int(time.time()) + ttl_s
        with self._lock:
            self.revoke(session_id)                             # one live link per session
            self._links[nonce] = {"sid": session_id, "exp": exp, "client": None, "uploads": 0}
            self._last = max(exp, time.time())
            if self._asleep:
                self.start()
        if self._server:
            t = threading.Timer(max(ttl_s, 0) + GRACE_S + 1, self.stop_if_idle)
            t.daemon = True
            t.start()
        return f"{self.base_url()}/c/{self._sign({'s': session_id, 'e': exp, 'n': nonce})}"

    def slots_for(self, token, ttl_s=600, client=None):
        sid = self._verify(token, client)
        if not self.vault.has_consent(sid):
            raise StoreError("no consent")
        ups = {s: self.vault.store.presigned_upload(session_key(sid, s), ttl_s=ttl_s) for s in SLOTS}
        return {"order": list(SLOTS), "slots": ups}

    def status(self, token, client=None):
        return {"received": self.vault.received(self._verify(token, client))}

    # ---- server
    def _handler(self):
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)

            def _client(self):
                return self.client_address[0], self.headers.get("User-Agent", "")

            def _gate(self):
                """Host: this computer's own address (no DNS rebinding). Origin: this page, or none. True if the request may go on."""
                host = self.headers.get("Host", "")
                if host.rsplit(":", 1)[0] not in {self.connection.getsockname()[0], outer.public_host, "127.0.0.1", "localhost"} or \
                        self.headers.get("Origin", "http://" + host) != "http://" + host:
                    self._send(403, '{"error":"refused"}')
                elif outer._blocked(self.client_address[0]):
                    self._send(429, '{"error":"too many tries, link expired"}')
                else:
                    return True

            def do_GET(self):
                if not self._gate():
                    return
                try:
                    if self.path.split("?")[0] == "/ping":
                        return self._send(200, PING, "text/html; charset=utf-8")
                    m = re.fullmatch(r"/(c|api/slots|api/status)/([\w.\-]+)", self.path.split("?")[0])
                    if not m:
                        return self._send(404, '{"error":"not found"}')
                    kind, token = m.groups()
                    if kind == "c":
                        code = 200
                        try:
                            outer._verify(token, self._client())
                        except StoreError:
                            if outer.page is None:
                                raise
                            outer._note_wrong(self.client_address[0])
                            code = 403
                        return self._send(code, PAGE if outer.page is None else outer.page, "text/html; charset=utf-8")
                    data = outer.slots_for(token, client=self._client()) if kind == "api/slots" else outer.status(token, self._client())
                    self._send(200, json.dumps(data))
                except StoreError as e:
                    outer._note_wrong(self.client_address[0])
                    self._send(403, json.dumps({"error": str(e)}))

            def do_POST(self):
                m = re.fullmatch(r"/upload/([\w.\-]+)", self.path.split("?")[0])
                if not m or not hasattr(outer.vault.store, "accept_upload"):
                    return self._send(404, '{"error":"not found"}')
                length = self.headers.get("Content-Length", "0")
                n = int(length) if length.isdigit() else 0
                data = self.rfile.read(n) if 0 < n <= MAX_IMAGE_BYTES else b""      # read first: the phone would not see an answer sent before the end of its upload
                if not self._gate():
                    return
                try:
                    if not data:
                        raise StoreError("empty or too large")
                    sid = outer.vault.store.verify_token(m.group(1))[0].split("/")[1]
                    outer._upload_link(sid, self._client())
                    key = outer.vault.store.accept_upload(m.group(1), data)
                    outer.vault.audit("stored", sid, slot=key.rsplit("/", 1)[1], bytes=n, via="phone")
                    self._send(200, '{"ok":true}')
                except TooMany as e:
                    self._send(429, json.dumps({"error": str(e)}))
                except StoreError as e:
                    if "token" in str(e):
                        outer._note_wrong(self.client_address[0])
                    self._send(403, json.dumps({"error": str(e)}))

        return H

    def start(self, tries=10):
        """Starts the server. If the port is taken (a second copy of the app, another program), the next ports are tried."""
        if self._server is None:
            last, self._asleep = None, False
            for p in range(self.requested_port, self.requested_port + tries) if self.requested_port else [self.port or 0]:
                try:
                    self._server = ThreadingHTTPServer((self.host, p), self._handler())
                    break
                except OSError as e:
                    last = e
            if self._server is None:
                raise StoreError(f"the phone server could not open a port: {last}")
            self.port = self._server.server_address[1]
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def candidates(self):
        from . import net
        return net.candidates()

    def base_url(self):
        return f"http://{self.public_host}:{self.port}"

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None