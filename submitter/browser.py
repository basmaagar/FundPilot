"""The browser the agent drives (Playwright, using the Edge or Chrome that is already installed: nothing to download).

What the agent sees is a short text description of the page (headings, alerts, and every control with a reference like r7).
It acts through these references only. Safety rules are enforced here, not left to the model:
  - requests to any host other than the portal's own are blocked;
  - the final submit button is only clicked after `approve()` says yes;
  - uploads come from the facts' files, never from a path the model invents."""
import os
import re
from urllib.parse import urlparse

SNAP_JS = r"""
() => {
  const T = (e) => (e ? (e.textContent || '').replace(/\s+/g, ' ').trim() : '');
  document.querySelectorAll('[data-ref]').forEach((e) => e.removeAttribute('data-ref'));
  const root = document.querySelector('main') || document.body;
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && (r.width > 0 || r.height > 0 || e.type === 'file'); };
  const byIds = (e, attr) => (e.getAttribute(attr) || '').split(/\s+/).filter(Boolean).map((i) => document.getElementById(i)).filter(Boolean);
  let n = 0; const controls = [];
  const labelOf = (e) => {
    if (e.id) { const l = document.querySelector('label[for="' + e.id + '"]'); if (l) return T(l); }
    const wrap = e.closest('label'); if (wrap) { const c = wrap.cloneNode(true); c.querySelectorAll('input,select,textarea').forEach((x) => x.remove()); return T(c); }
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
  return { url: location.href, h1: T(document.querySelector('h1')), step: cur ? T(cur) : '', alerts, notices, controls, lists: pairs };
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
        return self.page.evaluate(SNAP_JS)

    @staticmethod
    def render(s):
        out = [f"PAGE: {s['h1']}" + (f"  (current step: {s['step']})" if s.get("step") else "")]
        if s["alerts"]:
            out.append("ALERTS: " + " | ".join(s["alerts"]))
        if s["notices"]:
            out.append("NOTES: " + " | ".join(s["notices"]))
        for c in s["controls"]:
            bits = [f"[{c['ref']}] {c['kind']} \"{c['label']}\""]
            if c["kind"] in ("textbox", "select"):
                bits.append(f"value={c.get('value', '')!r}")
            if c["kind"] in ("radio", "checkbox"):
                bits.append("checked" if c.get("checked") else "unchecked")
            if c.get("options"):
                bits.append("options=" + "; ".join(c["options"]))
            if c.get("required"):
                bits.append("required")
            if c.get("badge"):
                bits.append(c["badge"])
            if c.get("status"):
                bits.append("status: " + c["status"])
            if c.get("hint"):
                bits.append("hint: " + c["hint"])
            if c.get("error"):
                bits.append("ERROR: " + c["error"])
            if c.get("disabled"):
                bits.append("disabled")
            if c.get("href"):
                bits.append("→ " + c["href"])
            out.append(" ".join(bits))
        for pairs in s["lists"]:
            out.append("DATA: " + "; ".join(f"{k}={v}" for k, v in pairs[:40]))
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
        return self._loc(ref).evaluate("e => e.id === 'submit'")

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
