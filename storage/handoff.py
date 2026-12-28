"""Phone handoff: the desktop shows a QR code, the phone opens a small page, takes the photos and
uploads each one with a short-lived presigned link (straight to S3, or to this server for the local
vault). The desktop app sees the images arrive in the vault and continues.

Plain HTTP on the local network is enough: the page uses the phone's own camera app through
<input type="file" capture>, which needs no HTTPS (unlike getUserMedia). Run the server only on a
network you trust; links expire after `ttl_s` and work for one session only.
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
        self._server = None

    # ---- links
    def _sign(self, payload):
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        return body + "." + hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]

    def _verify(self, token):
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
        return p["s"]

    def create_link(self, session_id, ttl_s=600):
        """URL for the QR code. Needs the session's consent (nothing is uploaded without it)."""
        if not self.vault.has_consent(session_id):
            from .vault import ConsentError
            raise ConsentError("record the consent before creating a phone link")
        self.vault.audit("handoff_link", session_id, ttl_s=ttl_s)
        return f"{self.base_url()}/c/{self._sign({'s': session_id, 'e': int(time.time()) + ttl_s})}"

    def slots_for(self, token, ttl_s=600):
        sid = self._verify(token)
        if not self.vault.has_consent(sid):
            raise StoreError("no consent")
        ups = {s: self.vault.store.presigned_upload(session_key(sid, s), ttl_s=ttl_s) for s in SLOTS}
        return {"order": list(SLOTS), "slots": ups}

    def status(self, token):
        return {"received": self.vault.received(self._verify(token))}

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

            def do_GET(self):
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
                            outer._verify(token)
                        except StoreError:
                            if outer.page is None:
                                raise
                            code = 403
                        return self._send(code, PAGE if outer.page is None else outer.page, "text/html; charset=utf-8")
                    data = outer.slots_for(token) if kind == "api/slots" else outer.status(token)
                    self._send(200, json.dumps(data))
                except StoreError as e:
                    self._send(403, json.dumps({"error": str(e)}))

            def do_POST(self):
                m = re.fullmatch(r"/upload/([\w.\-]+)", self.path.split("?")[0])
                if not m or not hasattr(outer.vault.store, "accept_upload"):
                    return self._send(404, '{"error":"not found"}')
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    if n <= 0 or n > MAX_IMAGE_BYTES:
                        raise StoreError("empty or too large")
                    key = outer.vault.store.accept_upload(m.group(1), self.rfile.read(n))
                    sid = key.split("/")[1]
                    outer.vault.audit("stored", sid, slot=key.rsplit("/", 1)[1], bytes=n, via="phone")
                    self._send(200, '{"ok":true}')
                except StoreError as e:
                    self._send(403, json.dumps({"error": str(e)}))

        return H

    def start(self, tries=10):
        """Starts the server. If the port is taken (a second copy of the app, another program), the next ports are tried."""
        if self._server is None:
            last = None
            for p in range(self.requested_port, self.requested_port + tries) if self.requested_port else [0]:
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