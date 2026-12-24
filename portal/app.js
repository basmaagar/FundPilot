/* Guichet Demo: the user interface. DEMONSTRATION ONLY: nothing is stored on a server or sent anywhere.
   Options in the address: ?variant=N (seeded changes of labels and field order), ?pdf_only=1, ?captcha=off,
   ?timeout=SECONDS (session timeout), ?today=YYYY-MM-DD (fixed date for tests). */
(function () {
  'use strict';
  const G = window.GD;
  const app = document.getElementById('app');
  const KEY = 'gd_state', OPTKEY = 'gd_opt', RKEY = 'gd_receipt';
  const DEMO_EMAIL = 'demo@guichet-demo.example', DEMO_CODE = '000000';
  const MAX_BYTES = 5 * 1024 * 1024;

  const parse = (s) => { try { return JSON.parse(s); } catch (e) { return null; } };
  const store = {
    get(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { sessionStorage.setItem(k, v); } catch (e) { /* private mode: state stays in memory */ } },
    del(k) { try { sessionStorage.removeItem(k); } catch (e) { /* ignore */ } },
  };
  const Q = new URLSearchParams(location.search);
  const saved = parse(store.get(OPTKEY)) || {};
  const numOr = (v, d) => (v !== null && v !== '' && !isNaN(+v) ? +v : d);
  const OPT = {
    variant: numOr(Q.get('variant'), saved.variant || 0),
    pdfOnly: Q.has('pdf_only') ? Q.get('pdf_only') === '1' : !!saved.pdfOnly,
    captchaOff: Q.has('captcha') ? Q.get('captcha') === 'off' : !!saved.captchaOff,
    timeout: numOr(Q.get('timeout'), saved.timeout || 1200),
    today: Q.get('today') || saved.today || null,
    testHooks: Q.get('test_hooks') === '1',      // exposes the robot code to automated tests only
  };
  store.set(OPTKEY, JSON.stringify(OPT));

  const S = Object.assign({ auth: false, expired: false, programme: null, data: {}, files: {}, done: {}, decl: { attest: false, cond: false, robot: false } },
    parse(store.get(KEY)) || {});
  const FILES = {};                     // File objects stay in memory only (they cannot be restored after a reload)
  const save = () => store.set(KEY, JSON.stringify(S));
  let lastActivity = Date.now();

  function today() {
    if (OPT.today && /^\d{4}-\d{2}-\d{2}$/.test(OPT.today)) { const [y, m, d] = OPT.today.split('-').map(Number); return new Date(Date.UTC(y, m - 1, d)); }
    const n = new Date(); return new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate()));
  }
  const program = () => G.PROGRAMS.find((p) => p.id === S.programme) || null;
  const ctx = () => ({ today: today(), program: program() || G.PROGRAMS[0] });

  // ---------------------------------------------------------------- tiny DOM helper
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') e.className = v;
      else if (k === 'text') e.textContent = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else if (v === true) e.setAttribute(k, '');
      else e.setAttribute(k, v);
    }
    for (const kid of kids.flat(Infinity)) { if (kid === null || kid === undefined || kid === false) continue; e.append(kid.nodeType ? kid : document.createTextNode(String(kid))); }
    return e;
  }
  const money = (s) => (s === '' || s == null ? '' : `${Number(s).toLocaleString('fr-FR')} MAD`);

  // ---------------------------------------------------------------- shell
  const STEPS = [['programme', 'Programme'], ['1', 'Identité'], ['2', 'Entreprise'], ['3', 'Projet'], ['4', 'Déclarations'], ['documents', 'Documents'], ['recapitulatif', 'Récapitulatif']];
  function shell(route, title, body) {
    document.title = `${title} · Guichet Démo Financement`;
    const nav = S.auth && route !== 'login' && route !== 'recu' ? h('nav', { 'aria-label': 'Étapes de la demande', class: 'steps' },
      h('ol', {}, STEPS.map(([r, t]) => h('li', { class: (r === route ? 'current ' : '') + (isDone(r) ? 'done' : ''), 'aria-current': r === route ? 'step' : null },
        h('a', { href: '#/' + (/^\d$/.test(r) ? 'etape/' + r : r) }, t))))) : null;
    const out = h('div', { class: 'wrap' },
      nav,
      h('main', { id: 'main' }, body),
      h('footer', {}, 'Portail fictif de démonstration, sans lien avec un organisme réel. Aucune donnée n\'est enregistrée ni transmise : tout reste dans cet onglet.'));
    app.replaceChildren(out);
    const h1 = app.querySelector('h1'); if (h1) { h1.setAttribute('tabindex', '-1'); h1.focus({ preventScroll: false }); }
  }
  function isDone(r) { return /^\d$/.test(r) ? !!S.done[r] : r === 'programme' ? !!S.programme : !!S.done[r]; }
  function renderHeader() {
    const hd = document.getElementById('hdr');
    hd.replaceChildren(h('div', { class: 'brand' }, h('span', { class: 'logo', 'aria-hidden': 'true' }, 'GD'), h('span', {}, 'Guichet Démo Financement')),
      S.auth ? h('button', { type: 'button', class: 'link', onclick: logout }, 'Se déconnecter') : null);
  }
  function logout() { S.auth = false; S.expired = false; save(); renderHeader(); go('login'); }

  // ---------------------------------------------------------------- routing
  function go(r) { if (location.hash === '#/' + r) route(); else location.hash = '#/' + r; }
  function route() {
    renderHeader();
    const m = /^#\/([^/]*)(?:\/(\d))?/.exec(location.hash) || [];
    let r = m[1] || (S.auth ? 'programme' : 'login'), n = m[2] ? +m[2] : 0;
    if (r !== 'login' && !S.auth) { r = 'login'; }
    if (r === 'login') return viewLogin();
    if (r === 'recu') return viewReceipt();
    if (r === 'programme') return viewProgramme();
    if (!S.programme) return go('programme');
    if (r === 'etape' && n >= 1 && n <= 4) { for (let i = 1; i < n; i++) if (!S.done[i]) return go('etape/' + i); return n === 4 ? viewDeclarations() : viewStep(n); }
    if (r === 'documents') { if (!S.done[4]) return go('etape/4'); return viewDocuments(); }
    if (r === 'recapitulatif') { if (!S.done.documents) return go('documents'); return viewRecap(); }
    return go('programme');
  }

  // ---------------------------------------------------------------- login
  function viewLogin() {
    const err = h('p', { class: 'error', role: 'alert', id: 'login-err' });
    const email = h('input', { id: 'login-email', name: 'email', type: 'email', autocomplete: 'username', required: true });
    const code = h('input', { id: 'login-code', name: 'code', type: 'text', inputmode: 'numeric', autocomplete: 'one-time-code', required: true });
    const form = h('form', { class: 'card', novalidate: true, onsubmit: (e) => {
      e.preventDefault();
      if (email.value.trim().toLowerCase() === DEMO_EMAIL && code.value.trim() === DEMO_CODE) { S.auth = true; S.expired = false; lastActivity = Date.now(); save(); go(S.programme ? 'programme' : 'programme'); }
      else err.textContent = 'Identifiants incorrects. Vérifiez l\'adresse e-mail et le code.';
    } },
      h('div', { class: 'field' }, h('label', { for: 'login-email' }, 'Adresse e-mail'), email),
      h('div', { class: 'field' }, h('label', { for: 'login-code' }, 'Code d\'accès'), code),
      err, h('button', { type: 'submit', class: 'primary' }, 'Se connecter'));
    shell('login', 'Connexion', [
      h('h1', {}, 'Connexion au guichet'),
      S.expired ? h('p', { class: 'notice warn', role: 'alert' }, 'Votre session a expiré par sécurité. Reconnectez-vous : votre brouillon est conservé.') : null,
      h('p', {}, 'Déposez une demande de financement en ligne : choix du programme, formulaire en quatre étapes, pièces justificatives, récapitulatif.'),
      h('aside', { class: 'notice' }, h('strong', {}, 'Compte de démonstration. '), `Adresse : ${DEMO_EMAIL}  ·  code : ${DEMO_CODE}`),
      form]);
  }

  // ---------------------------------------------------------------- programme
  function viewProgramme() {
    const cur = S.programme;
    const cards = G.PROGRAMS.map((p) => h('label', { class: 'prog' + (p.disabled ? ' off' : ''), for: 'prog-' + p.id },
      h('input', { type: 'radio', name: 'programme', id: 'prog-' + p.id, value: p.id, checked: cur === p.id, disabled: p.disabled || null, onchange: (e) => { choose(p.id); } }),
      h('span', {}, h('strong', {}, p.title), h('span', { class: 'sub' }, p.blurb))));
    const err = h('p', { class: 'error', role: 'alert' });
    shell('programme', 'Programme', [
      h('h1', {}, 'Choisissez un programme'),
      h('p', {}, 'Sélectionnez le dispositif correspondant à votre besoin. Les montants et les pièces demandés en dépendent.'),
      h('form', { novalidate: true, onsubmit: (e) => { e.preventDefault(); if (!S.programme) { err.textContent = 'Choisissez un programme pour continuer.'; return; } go('etape/1'); } },
        h('fieldset', { class: 'progs' }, h('legend', { class: 'sr' }, 'Programmes disponibles'), cards),
        err, h('button', { type: 'submit', class: 'primary' }, 'Continuer')),
    ]);
  }
  function choose(id) {
    if (S.programme && S.programme !== id) { S.files = {}; Object.keys(FILES).forEach((k) => delete FILES[k]); S.done = {}; }
    S.programme = id; save();
  }

  // ---------------------------------------------------------------- form steps
  function fieldIds(n) {
    let ids = G.orderFor(G.stepFields(n, S.data, ctx()), n, OPT.variant);
    if (!G.showExtra(OPT.variant)) ids = ids.filter((i) => !G.FIELDS[i].extra);
    return ids;
  }
  function renderField(id, errors) {
    const f = G.FIELDS[id], iid = G.inputId(id, OPT.variant), label = G.labelFor(id, OPT.variant), val = S.data[id] == null ? '' : S.data[id];
    const eid = 'err-' + iid, hid = 'hint-' + iid, hasErr = !!errors[id];
    const describe = [f.hint ? hid : null, hasErr ? eid : null].filter(Boolean).join(' ') || null;
    const common = { id: iid, name: id, 'aria-describedby': describe, 'aria-invalid': hasErr ? 'true' : null, required: f.optional ? null : true, 'aria-required': f.optional ? null : 'true' };
    let control;
    const upd = (e) => { S.data[id] = e.target.value; save(); };
    if (f.type === 'select') {
      control = h('select', Object.assign({ onchange: (e) => { upd(e); if (id === 'statut' || id === 'ville_residence') rerender(iid); } }, common),
        h('option', { value: '' }, '— Choisir —'), G.optionsOf(id, S.data, ctx()).map(([v, t]) => h('option', { value: v, selected: val === v ? true : null }, t)));
    } else if (f.type === 'textarea') {
      const counter = f.max ? h('span', { class: 'count', 'aria-hidden': 'true' }, `${String(val).length}/${f.max}`) : null;
      control = h('div', {}, h('textarea', Object.assign({ rows: f.rows || 3, oninput: (e) => { upd(e); if (counter) counter.textContent = `${e.target.value.length}/${f.max}`; } }, common), val), counter);
    } else if (f.type === 'radio') {
      control = h('div', { class: 'radios', role: 'radiogroup', 'aria-labelledby': 'lbl-' + iid }, G.optionsOf(id, S.data, ctx()).map(([v, t]) => h('label', { class: 'radio' },
        h('input', { type: 'radio', name: id, id: iid + '-' + v, value: v, checked: val === v ? true : null, onchange: upd }), t)));
    } else {
      const numeric = /\(MAD\)|Effectif|Emplois|salari|Employés|Nombre d|Numéro de CIN/.test(f.label[0]) && !/CIN/.test(f.label[0]);
      control = h('input', Object.assign({ type: 'text', inputmode: numeric ? 'numeric' : null, autocomplete: f.autocomplete || 'off', value: val, oninput: upd }, common));
    }
    return h('div', { class: 'field' + (hasErr ? ' invalid' : ''), 'data-field': id },
      f.type === 'radio' ? h('div', { class: 'lbl', id: 'lbl-' + iid }, label) : h('label', { for: iid }, label, f.optional ? '' : null),
      f.hint ? h('div', { class: 'hint', id: hid }, f.hint) : null, control,
      hasErr ? h('div', { class: 'error', id: eid, role: 'alert' }, errors[id]) : null);
  }
  let currentStepRender = null;
  function rerender(focusId) { if (currentStepRender) { currentStepRender(null, focusId); } }

  function viewStep(n) {
    const draw = (errors, focusId) => {
      errors = errors || {};
      const ids = fieldIds(n);
      const eKeys = Object.keys(errors);
      const summary = eKeys.length ? h('div', { class: 'summary', role: 'alert', tabindex: '-1', id: 'summary' },
        h('strong', {}, `Veuillez corriger ${eKeys.length} champ${eKeys.length > 1 ? 's' : ''} avant de continuer :`),
        h('ul', {}, eKeys.map((k) => h('li', {}, h('a', { href: '#' + G.inputId(k, OPT.variant), onclick: (e) => { e.preventDefault(); const t = document.getElementById(G.inputId(k, OPT.variant)) || document.getElementById(G.inputId(k, OPT.variant) + '-' + (G.optionsOf(k, S.data, ctx())[0] || [0])[0]); if (t) t.focus(); } },
          G.labelFor(k, OPT.variant)), ' : ', errors[k])))) : null;
      const form = h('form', { novalidate: true, class: 'card', onsubmit: (e) => {
        e.preventDefault();
        const errs = G.validateStep(n, S.data, ctx());
        if (Object.keys(errs).length) { S.done[n] = false; save(); draw(errs); const s = document.getElementById('summary'); if (s) s.focus(); return; }
        S.done[n] = true; save(); go('etape/' + (n + 1));
      } }, summary, ids.map((id) => renderField(id, errors)),
        h('div', { class: 'nav' },
          h('button', { type: 'button', class: 'secondary', onclick: () => go(n === 1 ? 'programme' : 'etape/' + (n - 1)) }, 'Précédent'),
          h('button', { type: 'submit', class: 'primary' }, 'Suivant')));
      shell(String(n), `Étape ${n} sur 4 : ${G.STEP_TITLES[n]}`, [
        h('p', { class: 'eyebrow' }, `Étape ${n} sur 4`), h('h1', {}, G.STEP_TITLES[n]),
        h('p', { class: 'muted' }, `Programme choisi : ${program().title}`), form]);
      if (focusId) { const t = document.getElementById(focusId); if (t) t.focus(); }
      else if (summary) { const s = document.getElementById('summary'); if (s) s.focus(); }
    };
    currentStepRender = draw; draw();
  }

  // ---------------------------------------------------------------- step 4: declarations and the robot check
  const CODE_CHARS = 'ACDEFHJKLMNPRTUVWXY34679';
  function viewDeclarations() {
    const D = S.decl; let code = '';
    const err = h('div', { class: 'error', role: 'alert', id: 'decl-err' });
    const robotBox = h('div', { class: 'robot' });
    const drawRobot = () => {
      const verified = D.robot;
      const cb = h('input', { type: 'checkbox', id: 'robot', name: 'robot', checked: verified ? true : null, disabled: verified ? true : null,
        onchange: (e) => {
          if (!e.target.checked) return;
          if (OPT.captchaOff) { D.robot = true; save(); drawRobot(); return; }
          e.target.checked = false; challenge();
        } });
      robotBox.replaceChildren(h('label', { for: 'robot', class: 'check' }, cb, ' Je ne suis pas un robot'), verified ? h('span', { class: 'ok' }, 'Vérifié') : null);
    };
    const challenge = (note) => {
      code = Array.from({ length: 5 }, () => CODE_CHARS[Math.floor(Math.random() * CODE_CHARS.length)]).join('');
      if (OPT.testHooks) window.guichetDemo.robotCode = code;
      const cv = h('canvas', { width: 220, height: 64, role: 'img', 'aria-label': 'Code de vérification en image' });
      const c = cv.getContext('2d'); c.fillStyle = '#eef1f0'; c.fillRect(0, 0, 220, 64);
      for (let i = 0; i < 7; i++) { c.strokeStyle = `rgba(${30 + i * 20},90,100,.45)`; c.beginPath(); c.moveTo(Math.random() * 220, Math.random() * 64); c.lineTo(Math.random() * 220, Math.random() * 64); c.stroke(); }
      c.font = 'bold 30px sans-serif'; c.textBaseline = 'middle';
      [...code].forEach((ch, i) => { c.save(); c.translate(18 + i * 38, 32 + (Math.random() * 10 - 5)); c.rotate((Math.random() - .5) * .6); c.fillStyle = '#1d2a35'; c.fillText(ch, 0, 0); c.restore(); });
      const inp = h('input', { id: 'robot-code', type: 'text', autocomplete: 'off', 'aria-label': 'Recopiez les caractères de l\'image' });
      const msg = h('div', { class: 'error', role: 'alert' }, note || '');
      robotBox.replaceChildren(h('div', { class: 'challenge' }, h('p', {}, 'Vérification de sécurité : recopiez les caractères de l\'image.'), cv, inp,
        h('button', { type: 'button', class: 'secondary', onclick: () => { if (inp.value.trim().toUpperCase() === code) { D.robot = true; save(); drawRobot(); } else { challenge('Code incorrect, réessayez avec la nouvelle image.'); } } }, 'Vérifier'), msg));
      inp.focus();
    };
    drawRobot();
    const chk = (id, key, text) => h('label', { class: 'check', for: id }, h('input', { type: 'checkbox', id, name: id, checked: D[key] ? true : null, onchange: (e) => { D[key] = e.target.checked; save(); } }), ' ' + text);
    const form = h('form', { novalidate: true, class: 'card', onsubmit: (e) => {
      e.preventDefault();
      const miss = [];
      if (!D.attest) miss.push('Vous devez attester l\'exactitude des informations.');
      if (!D.cond) miss.push('Vous devez accepter les conditions générales.');
      if (!D.robot) miss.push('La vérification « Je ne suis pas un robot » est obligatoire.');
      err.replaceChildren(...miss.map((m) => h('div', {}, m)));
      if (miss.length) { S.done[4] = false; save(); return; }
      S.done[4] = true; save(); go('documents');
    } },
      chk('attest', 'attest', 'J\'atteste sur l\'honneur l\'exactitude des informations fournies.'),
      chk('cond', 'cond', 'J\'ai pris connaissance des conditions générales et je les accepte.'),
      robotBox, err,
      h('div', { class: 'nav' }, h('button', { type: 'button', class: 'secondary', onclick: () => go('etape/3') }, 'Précédent'), h('button', { type: 'submit', class: 'primary' }, 'Suivant')));
    shell('4', 'Étape 4 sur 4 : Déclarations', [h('p', { class: 'eyebrow' }, 'Étape 4 sur 4'), h('h1', {}, 'Déclarations'), form]);
  }

  // ---------------------------------------------------------------- documents
  async function checkFile(file) {
    const n = file.name;
    if (!/^[A-Za-z0-9._-]+$/.test(n)) return 'Nom de fichier invalide : uniquement lettres, chiffres, point, tiret et tiret bas (pas d\'espace ni d\'accent).';
    const ext = n.includes('.') ? n.split('.').pop().toLowerCase() : '';
    const allowed = OPT.pdfOnly ? ['pdf'] : ['pdf', 'docx'];
    if (!allowed.includes(ext)) return `Format refusé : ${allowed.map((x) => x.toUpperCase()).join(' ou ')} uniquement.`;
    if (file.size === 0) return 'Le fichier est vide.';
    if (file.size > MAX_BYTES) return 'Fichier trop volumineux : 5 Mo maximum.';
    const head = String.fromCharCode(...new Uint8Array(await file.slice(0, 4).arrayBuffer()));
    if (ext === 'pdf' && !head.startsWith('%PDF')) return 'Le contenu de ce fichier n\'est pas un PDF valide.';
    if (ext === 'docx' && !head.startsWith('PK')) return 'Le contenu de ce fichier n\'est pas un document Word valide.';
    return true;
  }
  const kb = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} Ko` : `${(n / 1048576).toFixed(1)} Mo`);

  function viewDocuments() {
    const slots = G.slotsFor(S.programme, S.data);
    const rows = slots.map((s) => {
      const status = h('div', { class: 'slot-status', 'aria-live': 'polite', id: 'st-' + s.id });
      const draw = () => {
        const f = S.files[s.id];
        status.replaceChildren(...(f ? [h('span', { class: 'ok' }, `Reçu : ${f.name} (${kb(f.size)})`), ' ',
          h('button', { type: 'button', class: 'link', onclick: () => { delete S.files[s.id]; delete FILES[s.id]; S.done.documents = false; save(); draw(); } }, 'Retirer')] : []));
      };
      const input = h('input', { type: 'file', id: 'doc-' + s.id, name: 'doc-' + s.id, accept: OPT.pdfOnly ? '.pdf' : '.pdf,.docx', 'aria-describedby': 'st-' + s.id,
        onchange: async (e) => {
          const file = e.target.files[0]; if (!file) return;
          const r = await checkFile(file);
          if (r !== true) { status.replaceChildren(h('span', { class: 'error', role: 'alert' }, r)); e.target.value = ''; return; }
          S.files[s.id] = { name: file.name, size: file.size }; FILES[s.id] = file; S.done.documents = false; save(); draw();
        } });
      draw();
      return h('div', { class: 'slot', 'data-slot': s.id }, h('div', { class: 'slot-head' }, h('label', { for: 'doc-' + s.id }, s.label),
        h('span', { class: 'badge' + (s.required ? ' req' : '') }, s.required ? 'Obligatoire' : 'Facultatif')), input, status);
    });
    const err = h('div', { class: 'error', role: 'alert', id: 'docs-err' });
    const form = h('form', { novalidate: true, class: 'card', onsubmit: (e) => {
      e.preventDefault();
      const miss = slots.filter((s) => s.required && !S.files[s.id]).map((s) => `Pièce manquante : ${s.label}.`);
      err.replaceChildren(...miss.map((m) => h('div', {}, m)));
      if (miss.length) { S.done.documents = false; save(); return; }
      S.done.documents = true; save(); go('recapitulatif');
    } },
      h('p', { class: 'muted' }, `Formats acceptés : ${OPT.pdfOnly ? 'PDF' : 'PDF ou Word (.docx)'}, 5 Mo maximum par fichier. Le nom du fichier ne doit contenir ni espace ni accent.`),
      rows, err, h('div', { class: 'nav' }, h('button', { type: 'button', class: 'secondary', onclick: () => go('etape/4') }, 'Précédent'), h('button', { type: 'submit', class: 'primary' }, 'Suivant')));
    shell('documents', 'Pièces justificatives', [h('h1', {}, 'Pièces justificatives'), form]);
  }

  // ---------------------------------------------------------------- review and submit
  function displayValue(id) {
    const f = G.FIELDS[id], v = S.data[id] == null ? '' : String(S.data[id]);
    if (f.options) { const o = G.optionsOf(id, S.data, ctx()).find(([k]) => k === v); return o ? o[1] : v; }
    if (/MAD/.test(f.label[0]) && v) return money(v);
    return v;
  }
  function summaryRows() {
    const rows = [];
    for (const n of [1, 2, 3]) for (const id of G.orderFor(G.stepFields(n, S.data, ctx()), n, 0)) {
      if (G.FIELDS[id].extra && !S.data[id]) continue;
      rows.push({ step: n, id, label: G.labelFor(id, OPT.variant), value: displayValue(id) });
    }
    return rows;
  }
  function viewRecap() {
    const rows = summaryRows(), slots = G.slotsFor(S.programme, S.data);
    const problems = [];
    for (const n of [1, 2, 3]) if (Object.keys(G.validateStep(n, S.data, ctx())).length) problems.push([`Étape ${n} incomplète ou invalide.`, 'etape/' + n]);
    for (const s of slots) if (s.required && !S.files[s.id]) problems.push([`Pièce manquante : ${s.label}.`, 'documents']);
    const blocks = [1, 2, 3].map((n) => h('section', { class: 'card' }, h('div', { class: 'sec-head' }, h('h2', {}, G.STEP_TITLES[n]), h('a', { href: '#/etape/' + n }, 'Modifier')),
      h('dl', {}, rows.filter((r) => r.step === n).map((r) => [h('dt', {}, r.label), h('dd', {}, r.value || '—')]))));
    const files = h('section', { class: 'card' }, h('div', { class: 'sec-head' }, h('h2', {}, 'Pièces jointes'), h('a', { href: '#/documents' }, 'Modifier')),
      h('dl', {}, slots.map((s) => [h('dt', {}, s.label), h('dd', {}, S.files[s.id] ? S.files[s.id].name : (s.required ? 'MANQUANT' : 'Non fournie'))])));
    const btn = h('button', { type: 'button', class: 'primary', id: 'submit', disabled: problems.length ? true : null, onclick: submit }, 'Soumettre le dossier (démonstration)');
    shell('recapitulatif', 'Récapitulatif', [h('h1', {}, 'Récapitulatif de votre demande'),
      h('p', {}, `Programme : ${program().title}`),
      problems.length ? h('div', { class: 'summary', role: 'alert' }, h('strong', {}, 'Le dossier ne peut pas encore être soumis :'),
        h('ul', {}, problems.map(([m, r]) => h('li', {}, h('a', { href: '#/' + r }, m))))) : null,
      blocks, files, h('div', { class: 'nav' }, h('button', { type: 'button', class: 'secondary', onclick: () => go('documents') }, 'Précédent'), btn)]);
  }
  function submit() {
    const rows = summaryRows(), slots = G.slotsFor(S.programme, S.data);
    const body = { programme: S.programme, data: rows.map((r) => [r.label, r.value]), files: slots.filter((s) => S.files[s.id]).map((s) => [s.label, S.files[s.id].name]) };
    const ref = `DEMO-${today().getUTCFullYear()}-${G.hash32(JSON.stringify(body)).toString(16).toUpperCase().padStart(8, '0')}`;
    const rec = Object.assign({ reference: ref, programme_title: program().title, submitted_at: new Date().toISOString().slice(0, 19) + 'Z', demo: true }, body);
    store.set(RKEY, JSON.stringify(rec)); go('recu');
  }

  // ---------------------------------------------------------------- receipt
  function viewReceipt() {
    const rec = parse(store.get(RKEY));
    if (!rec) return go('programme');
    shell('recu', 'Récépissé', [
      h('h1', {}, 'Dossier enregistré (démonstration)'),
      h('p', { class: 'notice ok-box', role: 'status' }, 'Votre demande a été reçue par le portail de démonstration. Aucune donnée n\'a été transmise ni conservée.'),
      h('div', { class: 'card refbox' }, h('div', { class: 'muted' }, 'Numéro de référence'), h('div', { class: 'ref', id: 'reference' }, rec.reference),
        h('div', { class: 'muted' }, `Programme : ${rec.programme_title}`), h('div', { class: 'muted' }, `Enregistré le ${rec.submitted_at.replace('T', ' à ').replace('Z', ' UTC')}`)),
      h('section', { class: 'card' }, h('h2', {}, 'Informations enregistrées'), h('dl', {}, rec.data.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v || '—')]))),
      h('section', { class: 'card' }, h('h2', {}, 'Pièces reçues'), h('dl', {}, rec.files.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]))),
      h('details', {}, h('summary', {}, 'Détails techniques du récépissé (JSON)'), h('pre', { id: 'receipt-json' }, JSON.stringify(rec, null, 2))),
      h('div', { class: 'nav' }, h('button', { type: 'button', class: 'secondary', onclick: newRequest }, 'Nouvelle demande'))]);
  }
  function newRequest() {
    S.programme = null; S.data = {}; S.files = {}; S.done = {}; S.decl = { attest: false, cond: false, robot: false };
    Object.keys(FILES).forEach((k) => delete FILES[k]); store.del(RKEY); save(); go('programme');
  }

  // ---------------------------------------------------------------- session timeout
  ['click', 'keydown', 'input', 'change'].forEach((ev) => document.addEventListener(ev, () => { lastActivity = Date.now(); }, true));
  setInterval(() => {
    if (S.auth && (Date.now() - lastActivity) / 1000 > OPT.timeout) { S.auth = false; S.expired = true; save(); go('login'); route(); }
  }, 1000);

  window.addEventListener('hashchange', route);
  window.guichetDemo = { options: OPT, lastReceipt: () => parse(store.get(RKEY)), state: () => JSON.parse(JSON.stringify(S)) };
  route();
})();
