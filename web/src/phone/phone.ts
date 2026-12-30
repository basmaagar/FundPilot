/* La page que le téléphone ouvre avec le QR code. Le protocole est celui de storage/handoff.py : /api/slots, /api/status, puis un envoi signé par photo.
   La photo n'existe qu'en mémoire, le temps de la vérifier et de l'envoyer : ni stockage, ni journal, ni appel ailleurs que l'adresse signée. */
import { anneau, DE_FACE, maille } from '../visage'

type Slot = 'front' | 'back' | 'selfie'
interface Target { url: string; fields: Record<string, string> }
type Fault = 'expired' | 'offline' | 'send' | 'camera' | 'heavy' | 'format'

const MAX = 8 * 1024 * 1024 // storage/base.py : MAX_IMAGE_BYTES
const token = location.pathname.split('/').pop()
const app = document.getElementById('app')!
const camera = document.getElementById('camera') as HTMLInputElement
const gallery = document.getElementById('gallery') as HTMLInputElement

let targets: Record<Slot, Target>
let slot: Slot = 'front'
let photo: Blob | null = null
let preview = ''
let fromGallery = false
let elsewhere = false // FUNDPILOT_STORE=s3 : la photo va dans l'espace choisi par l'utilisateur, pas dans l'ordinateur
const sent = new Set<Slot>()

// ------------------------------------------------------------------ textes et dessins
const icon = (d: string) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`
const FLAT = icon('M3 8h18v9H3zM3 20.5h18M6.5 11.5h4M6.5 14h7')
const SUN = icon('M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4')
const CORNERS = icon('M3 8V4h4M17 4h4v4M21 16v4h-4M7 20H3v-4')
const CARD_TIPS = [[FLAT, 'Posez la carte à plat'], [SUN, 'Bonne lumière, sans reflet'], [CORNERS, 'Les 4 coins bien visibles']]
const SAY: Record<Slot, { title: string; alt: string; hint: string; tips: string[][] }> = {
  front: { title: 'Photographiez le recto de votre carte.', alt: 'Votre photo du recto', hint: 'Recto de la carte dans ce cadre', tips: CARD_TIPS },
  back: { title: 'Photographiez le verso de votre carte.', alt: 'Votre photo du verso', hint: 'Verso de la carte dans ce cadre', tips: CARD_TIPS },
  selfie: { title: 'Ajoutez votre selfie.', alt: 'Votre selfie', hint: 'Votre visage dans ce cadre', tips: [[SUN, 'Bonne lumière, sans reflet']] },
}
const place = () => (elsewhere ? 'votre espace FundPilot' : 'votre ordinateur')

// ------------------------------------------------------------------ écrans
interface Action { text: string; run: () => void; kind?: 'primary' | 'link' }

/** Un écran : un titre qui reçoit le focus, un contenu fixe (jamais de donnée reçue), des boutons. */
function screen(title: string, body: string, actions: Action[], step = -1) {
  const names = ['Recto', 'Verso', 'Terminé']
  const steps = step < 0 ? '' : `<ol class="steps" aria-label="Étapes">${names.map((n, i) => {
    const done = i < step || step === 2
    return `<li class="${done ? 'done' : i === step ? 'now' : ''}"${i === step ? ' aria-current="step"' : ''}><i aria-hidden="true">${done ? '✓' : i + 1}</i><span>${n}${i < step ? '<span class="sr"> (fait)</span>' : ''}</span></li>`
  }).join('')}</ol>`
  app.innerHTML = `${steps}<h1 tabindex="-1">${title}</h1>${body}<div class="actions"></div>`
  const box = app.querySelector('.actions')!
  for (const a of actions) {
    const b = document.createElement('button')
    b.type = 'button'
    b.className = a.kind ?? ''
    b.textContent = a.text
    b.onclick = a.run
    box.append(b)
  }
  document.title = `${title} - FundPilot`
  scrollTo(0, 0)
  app.querySelector('h1')!.focus({ preventScroll: true })
}
const stepOf = () => (slot === 'front' ? 0 : slot === 'back' ? 1 : 2)
const frame = (inside: string, still = false) => `<div class="guide"><div class="frame${slot === 'selfie' ? ' face' : ''}${still ? ' still' : ''}">${inside}<i></i><i></i><i></i><i></i></div></div>`

/** Le selfie : l'anneau et la maille de l'écran Identité, de face. Les poses à tourner se font sur l'ordinateur, qui les valide. */
const ring = () => `<div class="anneau"><svg class="traits" viewBox="-130 -130 260 260" role="img" aria-label="Anneau de progression. Pose 1 sur 1.">${
  anneau([], DE_FACE).map((etat, i) => `<rect class="${etat}" x="-2" y="-127" width="4" height="18" rx="2" transform="rotate(${i * 7.5})"/>`).join('')}</svg><svg class="maille" viewBox="0 0 120 120" role="img" aria-label="Dessin d’un visage de face">${
  maille(DE_FACE.lacet, DE_FACE.tangage).map((t) => `<${t.forme} class="${t.classe}" ${Object.entries(t.attributs).map(([k, x]) => `${k}="${x}"`).join(' ')}/>`).join('')}</svg></div>
  <p class="pose-n">Pose 1 sur 1</p><p class="consigne">${DE_FACE.texte}</p><p>${DE_FACE.aide}</p>`

const openCamera = () => { camera.setAttribute('capture', slot === 'selfie' ? 'user' : 'environment'); camera.click() }
const openGallery = () => gallery.click()

function shoot(note = '') {
  forget()
  const t = SAY[slot]
  screen(t.title, `${slot === 'selfie' ? ring() : frame(`<span>${t.hint}</span>`)}<ul class="tips">${t.tips.map(([i, x]) => `<li>${i}${x}</li>`).join('')}</ul>${note && `<p role="status">${note}</p>`}`, [
    { text: 'Prendre la photo', run: openCamera, kind: 'primary' },
    { text: 'Choisir dans la galerie', run: openGallery },
    slot === 'selfie' ? { text: 'Terminer sans selfie', run: finish, kind: 'link' } : { text: 'L’appareil photo ne s’ouvre pas ?', run: () => fault('camera'), kind: 'link' },
  ], stepOf())
}

function check() {
  preview = URL.createObjectURL(photo!)
  screen('Elle est nette ?', `${frame(`<img alt="${SAY[slot].alt}">`, true)}<p>Tout doit être lisible, sans flou ni reflet.</p>`, [
    { text: 'Utiliser cette photo', run: () => void send(), kind: 'primary' },
    { text: 'Reprendre', run: () => shoot() },
  ], stepOf())
  app.querySelector('img')!.src = preview
}

function finish() {
  forget()
  const kept = 'Cette page peut être fermée. Les photos ne sont pas gardées sur ce téléphone par FundPilot.' + (fromGallery ? ' Une photo choisie dans votre galerie y reste.' : '')
  screen('Photos envoyées.', `<svg class="sent" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="12"/><path pathLength="1" d="M6.5 12.5l3.8 3.8 7.4-8"/></svg>
    <p>Vous pouvez revenir sur votre ordinateur.</p><p class="kept">${kept}</p>`,
  sent.has('selfie') ? [] : [{ text: 'Ajouter un selfie (facultatif)', run: () => { slot = 'selfie'; shoot() } }], 2)
}

function fault(kind: Fault) {
  const gone = kind === 'expired'
  if (gone) forget()
  const pick: Action[] = [{ text: 'Prendre une autre photo', run: openCamera, kind: 'primary' }, { text: 'Choisir dans la galerie', run: openGallery }]
  const F: Record<Fault, [string, string, Action[]]> = {
    expired: ['Ce lien a expiré.', 'Retournez sur votre ordinateur et scannez un nouveau code.', [{ text: 'Vérifier à nouveau', run: () => void start(), kind: 'primary' }]],
    offline: ['Votre ordinateur ne répond pas.', 'Vérifiez que ce téléphone est sur le même Wi-Fi que l’ordinateur, puis réessayez.', [{ text: 'Réessayer', run: () => void start(), kind: 'primary' }]],
    send: ['La photo n’est pas partie.', `Vérifiez que ce téléphone est sur le même Wi-Fi que l’ordinateur. La photo est toujours là : vous n’avez pas à la reprendre.`,
      [{ text: 'Réessayer', run: () => void send(), kind: 'primary' }, { text: 'Reprendre la photo', run: () => shoot() }]],
    camera: ['L’appareil photo ne s’ouvre pas ?', 'Dans les réglages du téléphone, ouvrez les autorisations de votre navigateur (Safari, Chrome…) et autorisez l’appareil photo. Revenez ensuite sur cette page. Vous pouvez aussi choisir une photo déjà prise.',
      [{ text: 'Réessayer l’appareil photo', run: openCamera, kind: 'primary' }, { text: 'Choisir dans la galerie', run: openGallery }, { text: 'Retour', run: () => shoot(), kind: 'link' }]],
    heavy: ['Cette photo est trop lourde.', 'Elle dépasse 8 Mo et ce téléphone n’a pas pu la réduire. Prenez-en une autre ou choisissez un fichier plus léger.', pick],
    format: ['Ce fichier n’est pas une photo lisible.', 'Il faut une photo JPEG, PNG ou WebP. Prenez-en une autre avec l’appareil photo.', pick],
  }
  const [title, text, actions] = F[kind]
  screen(title, `<p role="alert" class="alert error">${text}</p>`, actions)
}

// ------------------------------------------------------------------ photo
/** Oublie la photo en mémoire et son aperçu. */
function forget() {
  if (preview) URL.revokeObjectURL(preview)
  preview = ''
  photo = null
  camera.value = gallery.value = ''
}

/** Une image plus petite part plus vite ; si le téléphone ne sait pas la décoder, le fichier d'origine. */
async function shrink(file: File): Promise<Blob> {
  try {
    const bmp = await createImageBitmap(file)
    const k = Math.min(1, 1800 / Math.max(bmp.width, bmp.height))
    const c = document.createElement('canvas')
    c.width = Math.round(bmp.width * k)
    c.height = Math.round(bmp.height * k)
    c.getContext('2d')!.drawImage(bmp, 0, 0, c.width, c.height)
    bmp.close()
    const blob = await new Promise<Blob | null>((r) => c.toBlob(r, 'image/jpeg', 0.92))
    if (blob?.size) return blob
  } catch { /* format inconnu du téléphone */ }
  return file
}

/** Les mêmes premiers octets que storage/base.py : un autre fichier serait refusé par l'ordinateur. */
async function accepted(b: Blob) {
  const h = new Uint8Array(await b.slice(0, 12).arrayBuffer())
  const text = String.fromCharCode(...h)
  return (h[0] === 0xff && h[1] === 0xd8 && h[2] === 0xff) || text.startsWith('\x89PNG\r\n\x1a\n') || (text.startsWith('RIFF') && text.slice(8) === 'WEBP')
}

async function picked(input: HTMLInputElement) {
  const file = input.files?.[0]
  if (!file) return
  const blob = await shrink(file)
  forget()
  if (!(await accepted(blob)) || (elsewhere && blob === file)) return fault('format') // vers S3, rien ne retirerait la position d'une photo d'origine
  if (blob.size > MAX) return fault('heavy')
  if (input === gallery) fromGallery = true
  photo = blob
  check()
}

// ------------------------------------------------------------------ envoi
class Refused extends Error {}

/** Même requête qu'avant ; XMLHttpRequest donne la progression. Le dépôt S3 garde fetch : suivre sa progression exigerait un réglage CORS de plus. */
async function post(to: Target, blob: Blob, progress: (ratio: number) => void) {
  if (Object.keys(to.fields).length) {
    const form = new FormData()
    for (const [k, v] of Object.entries(to.fields)) form.append(k, v)
    form.append('file', blob, slot + '.jpg')
    const r = await fetch(to.url, { method: 'POST', body: form })
    if (r.status === 403) throw new Refused('expired')
    if (!r.ok) throw new Error()
    return
  }
  await new Promise<void>((ok, no) => {
    const x = new XMLHttpRequest()
    x.open('POST', to.url)
    x.setRequestHeader('Content-Type', 'image/jpeg')
    x.timeout = 60000
    x.upload.onprogress = (e) => { if (e.lengthComputable) progress(e.loaded / e.total) }
    x.onload = () => (x.status === 200 ? ok() : no(x.status === 403 || x.status === 429 ? new Refused(x.responseText) : new Error()))
    x.onerror = x.ontimeout = () => no(new Error())
    x.send(blob)
  })
}

async function send() {
  const blob = photo!, to = targets[slot], known = !Object.keys(to.fields).length
  const text = `Envoi vers ${place()}…`
  screen(text, `<div class="progress"><span role="status">Gardez cette page ouverte.</span><div role="progressbar" aria-label="${text}" aria-valuemin="0" aria-valuemax="100"${known ? ' aria-valuenow="0"' : ''}><b style="width:0"></b></div></div>`, [], stepOf())
  const bar = app.querySelector('[role=progressbar]')!, fill = bar.querySelector('b')!, status = app.querySelector('[role=status]')!
  const show = (r: number) => { const n = Math.round(r * 100); fill.style.width = `${n}%`; if (known) bar.setAttribute('aria-valuenow', String(n)) }
  for (let attempt = 1; ; attempt++) {
    try {
      await post(to, blob, show)
      break
    } catch (e) {
      if (e instanceof Refused) return fault(/not an image/.test(e.message) ? 'format' : /too large/.test(e.message) ? 'heavy' : 'expired')
      if (attempt === 3) return fault('send')
      await new Promise((r) => setTimeout(r, 1200 * attempt))
      status.textContent = `Nouvel essai, ${attempt + 1} sur 3.`
      show(0)
    }
  }
  sent.add(slot)
  next()
}

function next() {
  const left = (['front', 'back'] as const).find((s) => !sent.has(s))
  if (!left) return finish()
  slot = left
  shoot()
}

async function start() {
  try {
    const r = await fetch('/api/slots/' + token, { cache: 'no-store' })
    if (!r.ok) return fault([403, 404, 429].includes(r.status) ? 'expired' : 'offline')
    targets = (await r.json()).slots
    const s = await fetch('/api/status/' + token, { cache: 'no-store' })
    if (s.ok) for (const x of (await s.json()).received as Slot[]) sent.add(x)
  } catch {
    return fault('offline')
  }
  elsewhere = new URL(targets.front.url, location.href).origin !== location.origin
  const pill = document.getElementById('private')!
  pill.querySelector('span')!.textContent = `Photo envoyée à ${place()} seulement`
  pill.hidden = false
  next()
}

for (const input of [camera, gallery]) input.onchange = () => void picked(input)
camera.addEventListener('cancel', () => { if (!photo) shoot('Aucune photo n’a été prise. Si l’appareil photo ne s’est pas ouvert, touchez l’aide ci-dessous ou choisissez une photo dans la galerie.') })
addEventListener('pagehide', forget)
addEventListener('pageshow', (e) => { if (e.persisted) location.reload() })
void start()

export {}
