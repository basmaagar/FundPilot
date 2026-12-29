"""The browser the agent drives (Playwright, using the Edge or Chrome that is already installed: nothing to download).

What the agent sees is a short text description of the page (headings, alerts, and every control with a reference like r7).
It acts through these references only. Safety rules are enforced here, not left to the model:
  - requests to any host other than the portal's own are blocked;
  - the final submit button is only clicked after `approve()` says yes;
  - uploads come from the facts' files, never from a path the model invents."""
import hashlib
import os
import re
from urllib.parse import urlparse

from agents.garde import detecter, nettoyer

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


def launch(p, headed=False):
    spec = os.environ.get("PORTAL_BROWSER", "")
    if spec.startswith("/") or spec.lower().endswith(".exe"):
        return p.chromium.launch(executable_path=spec, headless=not headed)
    for ch in ([spec] if spec else ["msedge", "chrome"]):
        try:
            return p.chromium.launch(channel=ch, headless=not headed)
        except Exception:
            continue
    for path in ("/usr/bin/google-chrome", "/usr/bin/chromium"):
        if os.path.exists(path):
            return p.chromium.launch(executable_path=path, headless=not headed)
    raise RuntimeError("No Edge or Chrome found: install one, or set PORTAL_BROWSER to its path")


class PortalError(Exception):
    pass


class Portal:
    def __init__(self, url, headed=False, approve=None, extra_hosts=(), slow_ms=0):
        self.url = url
        self.host = urlparse(url).netloc
        self.allowed = {self.host, *extra_hosts}
        self.headed = headed
        self.approve = approve or (lambda summary: False)       # the final submit needs a yes
        self.blocked = []
        self.connus = {urlparse(url).hostname or ""}            # hosts and addresses the page may legitimately show
        self.suspects, self._vus = [], set()                    # planted instructions found on the pages: [(where, [patterns])]
        self.pw = self.browser = self.page = None
        self.slow = slow_ms

    # ---------------------------------------------------------------- lifecycle
    def start(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = launch(self.pw, self.headed)
        ctx = self.browser.new_context(locale="fr-FR", viewport={"width": 1100, "height": 900})
        ctx.route("**/*", self._gate)
        self.page = ctx.new_page()
        self.page.goto(self.url)
        self.page.wait_for_selector("h1")
        return self

    def _gate(self, route):
        u = route.request.url
        if u.startswith(("data:", "blob:", "about:")) or urlparse(u).netloc in self.allowed:
            return route.continue_()
        self.blocked.append(u[:120])
        return route.abort()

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

    def recap_text(self):
        return self.page.evaluate("() => (document.querySelector('main')||document.body).innerText")[:4000]

    def click(self, ref):
        if self.is_final_submit(ref):
            if not self.approve(self.recap_text()):
                raise PortalError("The user has not approved the submission. Do not submit.")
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
        if not self.page.locator("#reference").count():
            return None
        pairs = self.page.evaluate("() => Array.from(document.querySelectorAll('main dl')).flatMap(dl => Array.from(dl.children).reduce((a,x,i,arr)=> x.tagName==='DT' ? a.concat([[x.textContent.trim(), (arr[i+1]||{}).textContent?.trim()||'']]) : a, []))")
        return {"reference": self.page.inner_text("#reference").strip(), "pairs": dict(pairs)}
