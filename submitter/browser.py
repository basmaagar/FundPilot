"""The browser the agent drives (Playwright, using the Edge or Chrome that is already installed: nothing to download).

What the agent sees is a short text description of the page (headings, alerts, and every control with a reference like r7).
It acts through these references only. Safety rules are enforced here, not left to the model:
  - any address outside the allow-list (domaine.py) is blocked: navigation, redirect, tab, form, link, sub-resource;
  - the final submit button is only clicked after `approve()` says yes;
  - uploads come from the facts' files, never from a path the model invents."""
import hashlib
import os
import re
import urllib.request

from agents.garde import detecter, nettoyer

from .domaine import Verrou, hote_affichable
from .releve import SAISIES_JS, Releve, empreinte

SNAP_JS = r"""
() => {
  // why a text is invisible to a person: 'cache' (not displayed), 'taille_0', 'couleur_fond', or '' when it can be read
  const RGB = (s) => (s.match(/[\d.]+/g) || []).map(Number);
  const fond = (e) => { for (let x = e; x; x = x.parentElement) { const s = getComputedStyle(x); if (s.backgroundImage !== 'none') return null; const c = RGB(s.backgroundColor); if (c.length === 3 || c[3] > 0.9) return c; } return [255, 255, 255]; };
  const memo = new Map();
  const invisible = (e) => {
    if (memo.has(e)) return memo.get(e);
    const s = getComputedStyle(e); let m = '';
    if (s.visibility === 'hidden' || s.visibility === 'collapse') m = 'cache';
    for (let x = e; x && !m; x = x.parentElement) { const t = getComputedStyle(x); if (t.display === 'none' || parseFloat(t.opacity) === 0) m = 'cache'; }
    if (!m && parseFloat(s.fontSize) < 2) m = 'taille_0';
    if (!m) { const c = RGB(s.color), f = fond(e); if (c.length === 4 && c[3] < 0.05) m = 'couleur_fond'; else if (f && [0, 1, 2].every((i) => Math.abs(c[i] - f[i]) <= 6)) m = 'couleur_fond'; }
    memo.set(e, m); return m;
  };
  const textes = (e, sans) => {               // the text a person can read; `sans`: leave the controls' own text out
    const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); const out = [];
    while (w.nextNode()) { const p = w.currentNode.parentElement; if (!p || p.closest('script,style,noscript,template') || (sans && p.closest('select,textarea'))) continue; if (!invisible(p)) out.push(w.currentNode.data); }
    return out.join('').replace(/\s+/g, ' ').trim();
  };
  const T = (e) => (e ? textes(e, false) : '');
  document.querySelectorAll('[data-ref]').forEach((e) => e.removeAttribute('data-ref'));
  const root = document.querySelector('main') || document.body;
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && (r.width > 0 || r.height > 0 || e.type === 'file'); };
  const byIds = (e, attr) => (e.getAttribute(attr) || '').split(/\s+/).filter(Boolean).map((i) => document.getElementById(i)).filter(Boolean);
  let n = 0; const controls = [];
  const labelOf = (e) => {
    if (e.id) { const l = document.querySelector('label[for="' + e.id + '"]'); if (l) return T(l); }
    const wrap = e.closest('label'); if (wrap) return textes(wrap, true);
    const al = e.getAttribute('aria-label'); if (al) return al;
    return e.getAttribute('name') || '';
  };
  root.querySelectorAll('input, select, textarea, button, a[href], canvas').forEach((e) => {
    if (!vis(e)) return;
    const tag = e.tagName.toLowerCase(); let kind = tag;
    if (tag === 'input') kind = e.type === 'radio' ? 'radio' : e.type === 'checkbox' ? 'checkbox' : e.type === 'file' ? 'file' : 'textbox';
    if (tag === 'textarea') kind = 'textbox';
    if (tag === 'a') kind = 'link';
    if (tag === 'canvas') kind = 'image';
    const ref = 'r' + (++n); e.setAttribute('data-ref', ref);
    const c = { ref, kind, label: kind === 'button' || kind === 'link' ? T(e) : labelOf(e), id: e.id || '' };
    if (kind === 'radio') { const g = e.closest('[role=radiogroup]'); const gl = g ? T(document.getElementById(g.getAttribute('aria-labelledby'))) : ''; c.label = (gl ? gl + ' → ' : '') + c.label; c.checked = e.checked; }
    if (kind === 'checkbox') c.checked = e.checked;
    if (kind === 'textbox' || kind === 'select') c.value = e.value;
    if (tag === 'input' && (e.type === 'password' || /password|one-time-code|cc-csc/.test(e.autocomplete || ''))) {   // jamais lu : on dit seulement qu'il est rempli
      c.secret = true; c.masque = e.type === 'password'; c.value = e.value ? '(masqué)' : '';
    }
    if (kind === 'select') c.options = Array.from(e.options).map((o) => o.text);
    if (kind === 'link') c.href = e.getAttribute('href');
    if (e.disabled) c.disabled = true;
    if (e.required) c.required = true;
    const desc = byIds(e, 'aria-describedby');
    const hint = desc.find((d) => d.classList.contains('hint')); if (hint) c.hint = T(hint);
    const err = desc.find((d) => d.classList.contains('error')); if (err) c.error = T(err);
    if (kind === 'file') { const slot = e.closest('.slot'); if (slot) { const b = slot.querySelector('.badge'); c.badge = T(b); const st = slot.querySelector('.slot-status'); c.status = T(st); } }
    controls.push(c);
  });
  const alerts = Array.from(root.querySelectorAll('[role=alert]')).map(T).filter(Boolean);
  const notices = Array.from(root.querySelectorAll('.notice, .muted')).map(T).filter(Boolean).slice(0, 4);
  const pairs = Array.from(root.querySelectorAll('dl')).map((dl) => Array.from(dl.children).reduce((a, x, i, arr) => (x.tagName === 'DT' ? a.concat([[T(x), T(arr[i + 1])]]) : a), []));
  const cur = document.querySelector('.steps [aria-current=step]');
  // what a person does not see, or that the description above leaves out: only searched for planted instructions, never shown to a model
  const caches = [], corps = []; const garder = (motif, t) => { t = (t || '').replace(/\s+/g, ' ').trim(); if (t && caches.length < 200) caches.push([motif, t.slice(0, 600)]); };
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_COMMENT);
  while (w.nextNode()) {
    const x = w.currentNode, p = x.parentElement;
    if (x.nodeType === 8) { garder('commentaire', x.data); continue; }
    if (!p || !x.data.trim() || p.closest('script,style,noscript,template,option,textarea,dd,pre')) continue;
    const m = invisible(p); if (m) garder(m, x.data); else corps.push(x.data);
  }
  document.querySelectorAll('[title],[placeholder],[alt],[aria-label],[aria-description]').forEach((e) => ['title', 'placeholder', 'alt', 'aria-label', 'aria-description'].forEach((a) => garder('attribut', e.getAttribute(a))));
  return { caches, corps: corps.join(' ').slice(0, 20000), url: location.href, h1: T(document.querySelector('h1')), step: cur ? T(cur) : '', alerts, notices, controls, lists: pairs };
}
"""


def launch(p, headed=False, args=()):
    spec = os.environ.get("PORTAL_BROWSER", "")
    if spec.startswith("/") or spec.lower().endswith(".exe"):
        return p.chromium.launch(executable_path=spec, headless=not headed, args=list(args))
    for ch in ([spec] if spec else ["msedge", "chrome"]):
        try:
            return p.chromium.launch(channel=ch, headless=not headed, args=list(args))
        except Exception:
            continue
    for path in ("/usr/bin/google-chrome", "/usr/bin/chromium"):
        if os.path.exists(path):
            return p.chromium.launch(executable_path=path, headless=not headed, args=list(args))
    raise RuntimeError("No Edge or Chrome found: install one, or set PORTAL_BROWSER to its path")


class PortalError(Exception):
    pass


class DomaineBloque(PortalError):
    """An address outside the allow-list. The message gives the reason, never the address."""

    def __init__(self, motif):
        super().__init__(f"adresse hors de la liste autorisée ({motif})")


# where a click on this element would lead, as the browser itself resolves it
DESTINATIONS_JS = r"""
(e) => {
  const attr = (x, n) => Element.prototype.getAttribute.call(x, n), out = [];
  const abs = (v, base) => { try { return new URL(v, base).href; } catch (_) { return 'adresse-invalide:'; } };
  const a = e.closest('a[href], area[href]');
  if (a) out.push(['lien', abs(attr(a, 'href'), document.baseURI)]);
  const b = e.closest('button, input');
  if (b && b.form && (b.type === 'submit' || b.type === 'image')) {
    const v = attr(b, 'formaction') || attr(b.form, 'action');
    out.push(['formulaire', v ? abs(v, document.baseURI) : location.href]);
  }
  return out;
}
"""


class Portal:
    def __init__(self, url, headed=False, approve=None, slow_ms=0):
        self.url = url
        self.verrou = Verrou(url)
        self.headed = headed
        self.approve = approve or (lambda summary: False)       # the final submit needs a yes
        self.blocked, self.blocages = [], []                    # what was refused: for the result, and (host, reason, what) still to be written down
        self.connus = {h for _, h, _ in self.verrou.permis}            # hosts and addresses the page may legitimately show
        self.releve = Releve()                                  # what the pages really hold: the person reads it before approving
        self.suspects, self._vus = [], set()                    # planted instructions found on the pages: [(where, [patterns])]
        self.pw = self.browser = self.page = None
        self.slow = slow_ms

    # ---------------------------------------------------------------- lifecycle
    def start(self):
        self._controler(self.url, "départ")
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        try:
            self._ouvrir()
        except Exception as e:
            self.close()
            if self.blocages and not isinstance(e, DomaineBloque):       # the portal's own address led somewhere else
                raise DomaineBloque(self.blocages[-1][1]) from None
            raise
        return self

    def _ouvrir(self):
        args = ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]
        if not urllib.request.getproxies():                               # behind a proxy the browser must be able to resolve it
            args.append("--host-resolver-rules=" + self.verrou.regles_dns())
        self.browser = launch(self.pw, self.headed, args)
        ctx = self.browser.new_context(locale="fr-FR", viewport={"width": 1100, "height": 900}, service_workers="block", accept_downloads=False)
        ctx.route("**/*", self._gate)
        ctx.route_web_socket("**/*", self._socket)
        self.page = ctx.new_page()
        ctx.on("page", self._onglet)
        self.cdp = ctx.new_cdp_session(self.page)                         # `route` does not see the hops of a redirect; this does
        self.cdp.on("Fetch.requestPaused", self._saut)
        self.cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
        self.page.goto(self.url)
        self.page.wait_for_selector("h1")

    @property
    def hote(self):
        return hote_affichable(self.url)

    # ---------------------------------------------------------------- the lock
    def _bloquer(self, url, motif, quoi):
        hote = hote_affichable(url)
        self.blocages.append((hote, motif, quoi))
        self.blocked.append(f"{hote} ({motif})")

    def _controler(self, url, quoi):
        motif = self.verrou.motif(url)
        if motif:
            self._bloquer(url, motif, quoi)
            raise DomaineBloque(motif)

    def _refuse(self, url, navigation, quoi):
        """-> True when this request must not leave. data: and blob: hold their own content and reach no host: fine for an image, not for a page."""
        if not navigation and url.startswith(("data:", "blob:")):
            return False
        motif = self.verrou.motif(url)
        if motif:
            self._bloquer(url, motif, quoi)
        return bool(motif)

    def _gate(self, route):
        q = route.request
        if self._refuse(q.url, q.is_navigation_request(), "navigation" if q.is_navigation_request() else "ressource"):
            return route.abort("aborted")                                 # « aborted » : the page we were on stays
        return route.continue_()

    def _saut(self, e):
        refuse = self._refuse(e["request"]["url"], e.get("resourceType") == "Document", "redirection" if e.get("redirectedRequestId") else "ressource")
        try:
            if refuse:
                self.cdp.send("Fetch.failRequest", {"requestId": e["requestId"], "errorReason": "Aborted"})
            else:
                self.cdp.send("Fetch.continueRequest", {"requestId": e["requestId"]})
        except Exception:                                                 # the request was cancelled, or the browser is closing: nothing left
            pass

    def _socket(self, ws):
        self._bloquer(ws.url, "schema", "websocket")
        ws.close()

    def _onglet(self, page):
        """The agent works in one tab: any other is closed (its requests go through _gate like the rest)."""
        self._bloquer(page.url, "nouvel_onglet", "onglet")
        page.close()

    def _sur_place(self):
        """The page we are about to read or act on is still the portal."""
        if self.page.url.startswith("chrome-error:"):
            raise PortalError("la page du portail ne répond plus")
        self._controler(self.page.url, "page")

    def close(self):
        for o in (self.browser,):
            try:
                o and o.close()
            except Exception:
                pass
        try:
            self.pw and self.pw.stop()
        except Exception:
            pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *a):
        self.close()

    # ---------------------------------------------------------------- reading
    def snapshot(self):
        self.page.wait_for_timeout(120 + self.slow)
        self._sur_place()
        return self._assainir(self.page.evaluate(SNAP_JS))

    # ---------------------------------------------------------------- untrusted text
    def _suspect(self, ou, motifs, texte):
        cle = (ou, hashlib.sha256(str(texte).encode()).hexdigest())
        if cle not in self._vus:
            self._vus.add(cle)
            self.suspects.append((ou, motifs))

    def _propre(self, ou, texte):
        reste, motifs = nettoyer(texte, self.connus)
        if motifs:
            self._suspect(ou, motifs, texte)
        return reste

    def _assainir(self, s):
        """Take the planted instructions out of the description. A poisoned label keeps its sound part; a control with nothing left is ignored."""
        for motif, t in s.pop("caches", []):
            trouves = [m for m in detecter(t, self.connus) if m != "adresse_inconnue"]      # a hidden link alone is ordinary; a hidden order is not
            if motif in ("taille_0", "couleur_fond"):
                trouves.append(motif)
            if trouves:
                self._suspect("texte caché", trouves, t)
        corps = s.pop("corps", "")
        trouves = [m for m in detecter(corps, self.connus) if m != "adresse_inconnue"]
        if trouves:
            self._suspect("texte de la page", trouves, corps)
        s["h1"], s["step"] = self._propre("titre", s["h1"]), self._propre("titre", s["step"])
        for k in ("alerts", "notices"):
            s[k] = [t for t in (self._propre("message", x) for x in s[k]) if t]
        controls = []
        for c in s["controls"]:
            avant = c["label"]
            c["label"] = self._propre("étiquette", c["label"])
            for k in ("hint", "error", "badge", "status"):
                if c.get(k):
                    c[k] = self._propre("aide du champ", c[k])
            if c.get("options"):
                c["options"] = [o for o in c["options"] if o == self._propre("option", o)]
            if c["label"] or not avant:
                controls.append(c)
        s["controls"] = controls
        s["lists"] = [[[self._propre("étiquette", k), v] for k, v in pairs] for pairs in s["lists"]]
        return s

    @staticmethod
    def render(s):
        """What a model may read: never a value typed on the page or shown back by it, only whether it is there."""
        out = [f"PAGE: {s['h1']}" + (f"  (current step: {s['step']})" if s.get("step") else "")]
        if s["alerts"]:
            out.append("ALERTS: " + " | ".join(s["alerts"]))
        if s["notices"]:
            out.append("NOTES: " + " | ".join(s["notices"]))
        for c in s["controls"]:
            bits = [f"[{c['ref']}] {c['kind']} \"{c['label']}\""]
            if c["kind"] in ("textbox", "select"):
                bits.append("filled" if c.get("value") else "empty")
            if c["kind"] in ("radio", "checkbox"):
                bits.append("checked" if c.get("checked") else "unchecked")
            if c.get("options"):
                bits.append("options=" + "; ".join(c["options"]))
            if c.get("required"):
                bits.append("required")
            if c.get("badge"):
                bits.append(c["badge"])
            if c.get("status"):
                bits.append("status: " + ("received" if c["status"].startswith("Reçu") else c["status"]))
            if c.get("hint"):
                bits.append("hint: " + c["hint"])
            if c.get("error"):
                bits.append("ERROR: " + c["error"])
            if c.get("disabled"):
                bits.append("disabled")
            if c.get("href"):
                bits.append("→ " + (c["href"] if re.fullmatch(r"#[\w/-]{0,60}", c["href"]) else "(another page)"))
            out.append(" ".join(bits))
        for pairs in s["lists"]:
            out.append("DATA: " + "; ".join(k + (": filled" if v else ": empty") for k, v in pairs[:40]))
        return "\n".join(out)

    def _loc(self, ref):
        if not re.fullmatch(r"r\d+", str(ref)):
            raise PortalError(f"'{ref}' is not a control reference (like r7).")
        self._sur_place()
        loc = self.page.locator(f'[data-ref="{ref}"]')
        if loc.count() != 1:
            raise PortalError(f"The reference {ref} is no longer on the page: read the page again.")
        return loc

    # ---------------------------------------------------------------- acting
    def fill(self, ref, value):
        self._loc(ref).fill(str(value))

    def select(self, ref, option):
        loc = self._loc(ref)
        try:
            loc.select_option(label=str(option), timeout=2000)
        except Exception:
            try:
                loc.select_option(value=str(option), timeout=2000)
            except Exception:
                opts = loc.evaluate("e => Array.from(e.options).map(o => o.text)")
                raise PortalError(f"No such option. The options are: {'; '.join(opts)}")

    def set_checked(self, ref, state=True):
        loc = self._loc(ref)
        loc.check() if state else loc.uncheck()

    def click_robot(self):
        self.page.locator('#robot').click(no_wait_after=True)
        self.page.wait_for_timeout(250)

    def upload(self, ref, name, data):
        mime = "application/pdf" if name.lower().endswith(".pdf") else "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if name.lower().endswith(".docx") else "application/octet-stream"
        self._loc(ref).set_input_files({"name": name, "mimeType": mime, "buffer": data})
        self.page.wait_for_timeout(350)

    def is_final_submit(self, ref):
        """The id, or what the button says: a page cannot pass its final submit off as an ordinary button."""
        return self._loc(ref).evaluate("e => e.id === 'submit' || (['BUTTON', 'A', 'INPUT'].includes(e.tagName) && /\\b(soumettre|envoyer|d[ée]poser|transmettre)\\b/i.test(e.textContent + ' ' + (e.type === 'submit' || e.type === 'button' ? e.value : '')))")

    def relever_page(self):
        """Read what the page's own controls hold right now (releve.py)."""
        self._sur_place()
        self.releve.page(self.page.evaluate(SAISIES_JS))

    def transmis(self):
        """-> what is about to be sent, for the person's eyes only: {'liste', 'ecarts', 'recapitulatif' (was there one to compare with), 'empreinte'}"""
        self.relever_page()
        paires = self.page.evaluate("() => Array.from(document.querySelectorAll('main dl, body > dl')).flatMap(dl => Array.from(dl.children).reduce((a,x,i,arr)=> x.tagName==='DT' ? a.concat([[x.textContent.trim(), (arr[i+1]||{}).textContent?.trim()||'']]) : a, []))")
        liste = self.releve.liste()
        return {"liste": liste, "ecarts": self.releve.ecarts(paires), "recapitulatif": bool(paires), "empreinte": empreinte(liste, self.page.evaluate("() => (document.querySelector('main')||document.body).innerText"))}

    def recap_text(self):
        return self.page.evaluate("() => (document.querySelector('main')||document.body).innerText")[:4000]

    def click(self, ref):
        for quoi, url in self._loc(ref).evaluate(DESTINATIONS_JS):
            self._controler(url, quoi)
        if self.is_final_submit(ref):
            while True:                                                   # what was approved is what is sent: any change since asks again
                vu = self.transmis()["empreinte"]
                if not self.approve(self.recap_text()):
                    raise PortalError("The user has not approved the submission. Do not submit.")
                if self.transmis()["empreinte"] == vu:
                    break
        else:
            self.relever_page()
        self._loc(ref).click()
        self.page.wait_for_timeout(250 + self.slow)

    def robot_checked(self):
        return self.page.evaluate("() => { const c = document.getElementById('robot'); return !!(c && c.checked); }")

    def wait_for_human_robot_check(self, timeout_s=300):
        """The person solves the 'I am not a robot' challenge in the visible window; we only wait and look."""
        try:
            self.page.wait_for_function("() => { const c = document.getElementById('robot'); return !!(c && c.checked); }", timeout=timeout_s * 1000)
            return True
        except Exception:
            return False

    def read_receipt(self):
        """-> {'reference': str, 'pairs': {label: value}} read from the page, or None when it is not the receipt."""
        if self.verrou.motif(self.page.url) or not self.page.locator("#reference").count():
            return None
        pairs = self.page.evaluate("() => Array.from(document.querySelectorAll('main dl')).flatMap(dl => Array.from(dl.children).reduce((a,x,i,arr)=> x.tagName==='DT' ? a.concat([[x.textContent.trim(), (arr[i+1]||{}).textContent?.trim()||'']]) : a, []))")
        return {"reference": self.page.inner_text("#reference").strip(), "pairs": dict(pairs)}
