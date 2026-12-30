import { useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, frame, post, upload, useView } from '../api'
import type { IdentityView, Side } from '../types'
import { Anneau } from '../Anneau'
import { Alert, Camera, Check, Expander, FilePick, Loading, Screen, Select, Tabs, Text, Viseur } from '../ui'
import { poseDe } from '../visage'

const SIDE: Record<Side, string> = { front: 'Recto', back: 'Verso' }
const IMAGES = '.jpg,.jpeg,.png,.webp'
interface Part { v: IdentityView; busy: boolean; send: (path: string, json?: unknown) => Promise<boolean>; photo: (path: string, f: Blob) => Promise<boolean> }

export default function Identity() {
  // la capture en cours et l'arrivée des photos du téléphone se suivent toutes seules
  const { view: v, error, busy, act, run, reload } = useView<IdentityView>('/identity', (x) => (x.live.running ? 700 : x.phone.link && !x.phone.taken ? 2000 : null))
  const go = useNavigate()
  const [saved, setSaved] = useState('')
  const [reading, setReading] = useState(false)
  const [stamp, setStamp] = useState(0) // change d'adresse les images après une nouvelle capture
  if (!v) return <Loading error={error} retry={reload} />
  const send = (path: string, json: unknown = {}) => act(async () => { const x = await post<IdentityView>('/identity/' + path, json); setStamp(Date.now()); return x })
  const photo = (path: string, f: Blob) => act(() => upload('/identity/' + path, f))
  const part = { v, busy, send, photo }
  const next = async () => { if (await run(() => post('/identity/continue'))) go('/dossier') }
  const read = async () => { setReading(true); await send('read'); setReading(false) }
  const save = () => run(async () => setSaved((await post<{ path: string }>('/identity/save')).path))
  // dit seulement quand c'est vrai : application ouverte sur cet ordinateur, pas de stockage distant
  const local = /^(localhost|127\.|\[::1\])/.test(location.hostname) && v.store !== 'S3Store'
  const s = v.settings
  const set = (json: object) => void send('settings', json)

  return (
    <Screen step={2} eyebrow="Étape 3 · Identité" title="Vérifier votre identité"
      lede="Votre CIN et votre visage sont comparés sur cet ordinateur. Les images sont lues ici, jamais par un modèle en ligne, et effacées après usage.">
      {v.route ? <p className="muted"><strong>Programme retenu :</strong> {v.route}. La vérification d’identité est nécessaire pour créer le dossier complet.</p>
        : <Alert>Aucun programme n’est encore retenu. Vous pouvez vérifier votre identité maintenant, mais choisissez un programme ou un objectif depuis l’accueil pour créer votre dossier.</Alert>}
      <Expander title="Réglages avancés (lecture de la carte, reconnaissance faciale)">
        <Select label="Moteur OCR" value={s.engine} options={v.engines.map((e) => ({ value: e, label: e }))} onChange={(engine) => set({ engine })}
          help="ensemble = RapidOCR + Tesseract, meilleure lecture par champ. Lancez python -m tools.bench_ocr pour comparer." />
        <Select label="Moteur de reconnaissance faciale" value={s.backend} options={v.backends.map((e) => ({ value: e, label: e }))} onChange={(backend) => set({ backend })} />
        <Check checked={s.cropped} onChange={(cropped) => set({ cropped })}>Les photos sont déjà recadrées sur la carte</Check>
        <p className="muted">Astuce : lancez d’abord face_match.py pour que le seuil vienne de vos propres mesures FAR/FRR.</p>
      </Expander>

      <h2>Confidentialité et consentement</h2>
      <Check checked={v.consent} disabled={busy} onChange={(agree) => send('consent', { agree })}>{v.consent_text}</Check>
      <button disabled={busy} onClick={() => { setSaved(''); void send('forget') }}>Supprimer mes données maintenant</button>
      <p className="muted" style={{ marginTop: '.6rem' }}>Stockage : {v.store}{v.encrypted && ' (chiffré)'} - images supprimées après traitement, au plus {v.minutes} min.</p>

      <h2 id="cin">Votre CIN</h2>
      <p>{local && 'Votre CIN reste chez vous. '}<a className="why" href="/concept#preuve" target="_blank" rel="noreferrer">Pourquoi ce scan ?<span className="sr"> (nouvel onglet)</span></a></p>
      <Scanner v={v} reading={reading} />
      <Tabs label="Comment fournir votre CIN" tabs={[
        { name: 'Caméra en direct', body: <Live {...part} stamp={stamp} /> },
        { name: 'Téléverser des photos', body: <Uploads {...part} /> },
        { name: 'Utiliser mon téléphone', body: <Phone {...part} /> },
      ]} />
      {error && <Alert level="error">{error}</Alert>}
      <button className="primary" disabled={busy || !v.ready} onClick={read}>{busy ? 'Un instant…' : 'Lire la carte'}</button>
      {!v.ready && <p className="muted" style={{ marginTop: '.5rem' }}>Il faut le recto et le verso.</p>}
      {v.cards && (
        <Veil what="les photos de la carte"><div className="grid2 photos">
          {v.cards.map((c) => !c.found ? <Alert key={c.side} level="error">{c.label} : carte introuvable. Reprenez la photo sur une surface unie et contrastée.</Alert> : (
            <figure key={c.side}>
              <img src={`/api/identity/image/card/${c.side}?${stamp}`} alt={`${c.label} de la carte, redressé`} />
              <figcaption>{c.label}</figcaption>
              {!c.ok && <Alert level="warning">{c.label} : {c.problems.join(', ')} - il vaut mieux reprendre la photo.</Alert>}
            </figure>
          ))}
        </div></Veil>
      )}

      {v.fields && <Correction key={v.fields.map((f) => f.value).join('|')} {...part} />}

      {v.can_compare && (
        <>
          <h2>Comparaison du visage</h2>
          <Camera label="Prendre un selfie" disabled={busy} onShot={(b) => photo('face/check', b)} />
          <FilePick label="selfie" accept={IMAGES} hint="...ou téléverser un selfie (JPEG, PNG ou WebP)" disabled={busy} onFile={(f) => photo('face/check', f)} />
          {v.phone_selfie && <button disabled={busy} onClick={() => act(() => call('/identity/face/check', { form: new FormData() }))}>Utiliser le selfie du téléphone</button>}
        </>
      )}
      {v.face && <Alert level={v.face.match ? 'success' : 'error'}>similarité {v.face.score.toFixed(3)} / seuil {v.face.threshold.toFixed(3)} : {v.face.match ? 'CORRESPOND' : 'NE CORRESPOND PAS'}</Alert>}

      {v.face?.match && v.poses.length > 0 && <Poses {...part} />}

      {v.decision !== null && (
        <>
          <h2>Résultat</h2>
          <Alert level={v.verified ? 'success' : 'warning'}><strong>{v.verified ? 'IDENTITÉ VÉRIFIÉE' : 'IDENTITÉ NON VÉRIFIÉE'}</strong></Alert>
          {v.verified && <p className="muted">Vos photos et la lecture de la carte ont été supprimées ; seules les données que vous avez confirmées restent, en mémoire.</p>}
          <Expander title="Détail du résultat"><pre>{JSON.stringify(masked(v.decision), null, 2)}</pre></Expander>
          {!v.verified && <p className="muted">L’identité doit être vérifiée pour créer le dossier : reprenez la photo du visage ou le test de présence ci-dessus.</p>}
          <div className="row">
            {v.verified && <button className="primary" disabled={busy} onClick={next}>Continuer : préparer mon dossier</button>}
            <button disabled={busy} onClick={save}>Enregistrer</button>
          </div>
          <p className="muted">« Enregistrer » écrit ce résultat, avec les données que vous avez confirmées mais sans photo, dans un fichier de cet ordinateur (data/applications). Il y reste jusqu’à ce que vous l’effaciez.</p>
          {saved && <Alert level="success">Enregistré : {saved}</Alert>}
        </>
      )}
    </Screen>
  )
}

const HIDDEN = '••••••'

/** Le résultat affiché garde les noms des champs, jamais leurs valeurs. */
function masked(decision: unknown) {
  const d = decision as { data?: object }
  return { ...d, data: Object.fromEntries(Object.keys(d.data ?? {}).map((k) => [k, HIDDEN])) }
}

/** Une image de la carte reste floue tant que la personne ne demande pas à la voir. */
function Veil({ what, children }: { what: string; children: ReactNode }) {
  const [shown, setShown] = useState(false)
  return <div className={shown ? 'veil' : 'veil on'}><button type="button" aria-pressed={shown} onClick={() => setShown(!shown)}>{shown ? 'Masquer' : 'Afficher'} {what}</button>{children}</div>
}

/** Où en est la carte, d'après ce que le serveur a vraiment reçu. */
function cardState(v: IdentityView, reading: boolean) {
  if (reading) return 'Lecture en cours'
  if (v.fields) return 'Carte lue · sur ce poste'
  if (v.confirmed) return 'Données confirmées' // la lecture a été effacée, les données confirmées restent
  if (v.ready) return 'Recto et verso reçus'
  const got = [...v.uploaded, ...v.live.captured]
  return got.length ? `${SIDE[got[0]]} reçu` : 'En attente de la carte'
}

/** Panneau aubergine : le viseur et sa carte spécimen, puis le nom des champs reconnus, sans leur valeur. */
function Scanner({ v, reading }: { v: IdentityView; reading: boolean }) {
  const { fields } = v
  const name = (label: string) => label.replace(/ \((non lu|!|AAAA-MM-JJ)\)/g, '')
  const got = fields?.filter((f) => f.value).length ?? 0
  return (
    <section className="scanner nuit" aria-label="Lecture de la carte">
      <p className="scan-head"><span>Lecture de la CIN</span><span>{cardState(v, reading)}</span></p>
      <Viseur />
      <div>
        <h3>Champs reconnus · valeurs masquées</h3>
        <p role="status">{reading ? 'Lecture en cours…' : fields ? `${got} champ(s) sur ${fields.length}` : 'Les champs apparaîtront ici après la lecture, sans leur valeur.'}</p>
        {fields && !reading && <ul className="lus">{fields.map((f) => <li key={f.key}>{name(f.label)} <span>{f.value ? <>{HIDDEN} {f.sure ? '✓ lu' : <span className="doute">! à vérifier</span>}</> : '– non lu'}</span></li>)}</ul>}
      </div>
    </section>
  )
}

/** Une pose à la fois, guidée par l'anneau. Le guide ne valide rien : la pose suivante vient quand le serveur a accepté la photo de celle-ci. */
function Poses({ v, busy, send, photo }: Part) {
  const poses = v.poses.map((p) => poseDe(p.name))
  const i = v.poses.findIndex((p) => !p.result?.ok)
  const fini = i < 0, p = fini ? null : poses[i], refus = fini ? null : v.poses[i].result
  const dit = fini ? 'Toutes les poses sont réussies' : `Pose ${i + 1} sur ${poses.length}`
  return (
    <>
      <h2>Test de présence réelle : suivez l’anneau</h2>
      <section className="card poses" aria-label="Poses du visage">
        <Anneau faites={poses.filter((_, j) => v.poses[j].result?.ok)} enCours={p} dit={`Anneau de progression. ${dit}.`} />
        <div>
          <div role="status">
            <p className="pose-n">{fini ? 'Terminé' : dit}</p>
            <p className="consigne">{p ? p.texte : 'Parfait, c’est terminé.'}</p>
          </div>
          {p ? (
            <div key={i}>
              <p>{p.aide} Gardez la pose, puis prenez la photo.</p>
              {refus && <Alert level="error">{refus.text}</Alert>}
              <Camera label={`Ouvrir la caméra (pose ${i + 1})`} disabled={busy} onShot={(b) => photo(`pose/${i}`, b)} />
              <FilePick label={`photo de la pose ${i + 1}`} accept={IMAGES} hint="...ou téléverser la photo" disabled={busy} onFile={(f) => photo(`pose/${i}`, f)} />
              <button disabled={busy} onClick={() => send('poses')}>Nouvelles poses au hasard</button>
            </div>
          ) : v.verified && <p><span className="badge eligible">Visage : concordant</span><span className="badge eligible">Présence : confirmée</span></p>}
          <p className="muted">Indication seulement : ce contrôle n’est pas une certification d’identité.</p>
        </div>
      </section>
    </>
  )
}

function Live({ v, busy, send, stamp }: Part & { stamp: number }) {
  const [cam, setCam] = useState('0')
  const [shot, setShot] = useState('')
  const { running, side, captured, error } = v.live
  useEffect(() => {
    if (!running) return
    let on = true, t = 0, url = ''
    const loop = async () => {
      const b = await frame()
      if (!on) return
      if (b) { const old = url; url = URL.createObjectURL(b); setShot(url); URL.revokeObjectURL(old) }
      t = window.setTimeout(loop, 200)
    }
    void loop()
    return () => { on = false; clearTimeout(t); setShot(''); URL.revokeObjectURL(url) }
  }, [running])
  const start = (s: Side) => send('live', { side: s, source: cam.trim() })
  return (
    <>
      <Text label="Caméra (0 = webcam par défaut)" value={cam} inputMode="numeric" onChange={setCam} />
      {running && side && (
        <div className="live">
          <p role="status">Placez le {SIDE[side].toLowerCase()} de la carte dans le cadre : la photo se prend toute seule.</p>
          {shot && <img src={shot} alt="Aperçu de la caméra de l’ordinateur" />}
        </div>
      )}
      {error && <Alert level="error">{error}</Alert>}
      <div className="row">
        <button className="primary" disabled={busy || running} onClick={() => start('front')}>Capturer le RECTO</button>
        <button disabled={busy || running} onClick={() => start('back')}>Capturer le VERSO</button>
        <button disabled={busy} onClick={() => send('clear')}>{running ? 'Arrêter et effacer' : 'Effacer les captures'}</button>
      </div>
      {captured.length > 0 && <Veil what="les captures"><div className="grid2 photos">{captured.map((s) => <figure key={s}><img src={`/api/identity/image/live/${s}?${stamp}-${captured.length}`} alt={`${SIDE[s]} capturé`} /><figcaption>{SIDE[s]} capturé</figcaption></figure>)}</div></Veil>}
      {captured.length === 2 && <Alert level="success">Les deux faces sont capturées. Cliquez sur « Lire la carte » ci-dessous.</Alert>}
    </>
  )
}

function Uploads({ v, busy, photo }: Part) {
  return (
    <div className="grid2">
      {(['front', 'back'] as const).map((s) => (
        <div key={s}>
          <p>{SIDE[s]}</p>
          <FilePick label={SIDE[s]} accept={IMAGES} hint="JPEG, PNG ou WebP · 8 Mo au plus" disabled={busy} done={v.uploaded.includes(s) ? `${SIDE[s]} reçu` : undefined} onFile={(f) => photo(`photo/${s}`, f)} />
        </div>
      ))}
    </div>
  )
}

function Phone({ v, busy, send }: Part) {
  const p = v.phone
  if (!v.consent) return <Alert>Cochez d’abord la case de consentement ci-dessus : rien n’est envoyé sans elle.</Alert>
  if (!p.built) return <Alert level="error">Page du téléphone non construite : le transfert depuis le téléphone est indisponible. Lancez <code>npm --prefix web run build</code>, puis relancez FundPilot. En attendant, utilisez la webcam ou des fichiers.</Alert>
  return (
    <>
      {p.taken && <Alert level="success">Photos reçues et supprimées du stockage. Cliquez sur « Lire la carte » ci-dessous.</Alert>}
      {p.hosts.length === 0 && <Alert level="error">Cet ordinateur n’est connecté à aucun réseau : le téléphone ne peut pas l’atteindre. Connectez-vous au Wi-Fi (ou activez le point d’accès mobile de Windows et connectez-y le téléphone), puis rechargez la page.</Alert>}
      {p.hosts.length > 1 && <Select label="Adresse de l’ordinateur que le téléphone utilisera" value={p.host} options={p.hosts.map((h) => ({ value: h.ip, label: h.label }))} onChange={(host) => send('phone', { host })}
        help="Choisissez celle du même Wi-Fi que le téléphone. Les adaptateurs virtuels (Docker, WSL, VirtualBox) ne fonctionnent pas." />}
      <button disabled={busy} onClick={() => send('phone')}>{p.taken ? 'Reprendre les photos avec le téléphone' : 'Afficher le QR code'}</button>
      {p.link && !p.taken && (
        <div style={{ marginTop: '1rem' }}>
          {p.qr ? <img className="qr" src={p.qr} alt="QR code du lien pour le téléphone" /> : <Alert level="warning">L’image QR nécessite le paquet « qrcode » (pip install qrcode). Saisissez plutôt l’adresse ci-dessous dans le navigateur du téléphone.</Alert>}
          <pre>{p.link}</pre>
          <p className="muted">Scannez avec l’appareil photo du téléphone. Le téléphone doit être sur le même Wi-Fi (pas en données mobiles, pas sur un réseau invité). Le lien dure 10 minutes, ne sert qu’une fois, pour un seul téléphone, et ne vaut que pour cette session. L’ordinateur n’écoute le réseau que pendant ce temps.</p>
          <p role="status">Reçu depuis le téléphone : {p.received.length ? p.received.join(', ') : 'rien pour l’instant'}</p>
          {p.card_ready && <Alert>La carte est arrivée. En attente du selfie (facultatif). <button disabled={busy} onClick={() => send('phone-take')}>Continuer sans le selfie</button></Alert>}
        </div>
      )}
      <div style={{ marginTop: '1rem' }}>
        <Expander title="Le téléphone n’arrive pas à ouvrir le lien ?">
          <p>1. {p.link ? 'Scannez ce code de test.' : 'Affichez d’abord le QR code, puis scannez ce code de test.'} Si le téléphone affiche une coche verte, le réseau est bon et seul le vrai lien pose problème.</p>
          {p.ping_qr && <img className="qr" style={{ width: '10rem' }} src={p.ping_qr} alt="QR code de test" />}
          <pre>{p.ping}</pre>
          <p>2. Si rien ne s’ouvre : le téléphone et l’ordinateur ne sont pas sur le même réseau, ou Windows bloque le port. Lancez ceci une fois dans PowerShell ouvert en administrateur, et gardez le Wi-Fi en réseau <em>privé</em> :</p>
          <pre>{p.firewall}</pre>
          <p className="muted">Ou lancez <code>python -m storage.phone_check</code> dans le dossier du projet : il indique lequel de ces points pose problème.</p>
        </Expander>
      </div>
    </>
  )
}

function Correction({ v, busy, send }: Part) {
  const [form, setForm] = useState<Record<string, string>>(() => Object.fromEntries(v.fields!.map((f) => [f.key, f.value])))
  const [shown, setShown] = useState(false)
  const [checked, setChecked] = useState(false)
  const missing = v.fields!.filter((f) => !f.read)
  const typed = missing.some((f) => form[f.key].trim())
  // une remarque de lecture cite parfois la valeur lue, entre guillemets
  const note = (t: string) => (shown ? t : t.replace(/'[^']*'|"[^"]*"/g, HIDDEN))
  return (
    <>
      <h2>Vérifiez et corrigez les données</h2>
      {v.flags.map((f) => <Alert key={f} level="warning">{f}</Alert>)}
      {v.mrz && <Alert level={v.mrz.ok ? 'success' : 'warning'}>Chiffres de contrôle MRZ : {v.mrz.ok ? 'tous valides' : `certains échouent (${v.mrz.failed.join(', ')})`}</Alert>}
      {missing.length > 0 && <Alert level="warning">
        Champs non lus : {missing.map((f) => f.label.replace(' (non lu)', '')).join(', ')}. Reprenez la photo de la carte (bien à plat, sans reflet), ou saisissez ces champs à la main ci-dessous.{' '}
        <button type="button" disabled={busy} onClick={() => { void send('clear'); document.getElementById('cin')?.scrollIntoView() }}>Reprendre la photo</button>
      </Alert>}
      <p>Les valeurs sont masquées. Affichez-les, à l’abri des regards, le temps de les comparer à votre carte.</p>
      <button type="button" aria-pressed={shown} onClick={() => setShown(!shown)}>{shown ? 'Masquer les valeurs' : 'Afficher les valeurs pour les vérifier'}</button>
      <form className={shown ? '' : 'masked'} onSubmit={(e) => { e.preventDefault(); setShown(false); void send('confirm', { ...form, manual_ok: checked }) }}>
        <div className="grid2" style={{ gap: '0 1.2rem' }}>
          {v.fields!.map((f) => <Text key={f.key} label={f.label} value={form[f.key]} help={f.sure ? note(f.note) || undefined : undefined} warn={f.sure ? undefined : note(f.note)} onChange={(x) => setForm({ ...form, [f.key]: x })} />)}
        </div>
        {typed && <Check checked={checked} onChange={setChecked}>J’ai comparé à ma carte les champs que j’ai saisis à la main.</Check>}
        <button className="primary" disabled={busy || (typed && !checked)}>Confirmer les données</button>
      </form>
      {v.confirmed && <div style={{ marginTop: '1rem' }}><Alert level="success">Données confirmées.</Alert></div>}
    </>
  )
}
