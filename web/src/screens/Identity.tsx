import { useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, post, upload, useView } from '../api'
import type { IdentityView, Side } from '../types'
import { Alert, Camera, Check, Expander, FilePick, Loading, Screen, Select, Tabs, Text } from '../ui'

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
  const s = v.settings
  const set = (json: object) => void send('settings', json)

  return (
    <Screen step={2} eyebrow="Étape 3 · Identité" title="Vérifier votre identité"
      lede="Votre CIN et votre visage sont comparés sur cet ordinateur. Les images restent locales et sont effacées après usage ; seul le secours Gemini, désactivé par défaut et soumis à votre consentement, enverrait des extraits.">
      {v.route ? <p className="muted"><strong>Programme retenu :</strong> {v.route}. La vérification d’identité est nécessaire pour créer le dossier complet.</p>
        : <Alert>Aucun programme n’est encore retenu. Vous pouvez vérifier votre identité maintenant, mais choisissez un programme ou un objectif depuis l’accueil pour créer votre dossier.</Alert>}
      <Expander title="Réglages avancés (lecture de la carte, reconnaissance faciale)">
        <Select label="Moteur OCR" value={s.engine} options={v.engines.map((e) => ({ value: e, label: e }))} onChange={(engine) => set({ engine })}
          help="ensemble = RapidOCR + Tesseract, meilleure lecture par champ. Lancez python -m tools.bench_ocr pour comparer." />
        <Check checked={s.use_gemini} onChange={(use_gemini) => set({ use_gemini })}>Secours Gemini vision (un champ à la fois). Seuls les champs peu fiables sont envoyés, et seulement si vous y consentez plus bas.</Check>
        {s.use_gemini && !v.gemini_key && <p className="muted">Aucune clé Gemini configurée (<code>GEMINI_API_KEYS</code> dans <code>.env</code>) : le secours reste désactivé.</p>}
        <Select label="Moteur de reconnaissance faciale" value={s.backend} options={v.backends.map((e) => ({ value: e, label: e }))} onChange={(backend) => set({ backend })} />
        <Check checked={s.cropped} onChange={(cropped) => set({ cropped })}>Les photos sont déjà recadrées sur la carte</Check>
        <p className="muted">Astuce : lancez d’abord face_match.py pour que le seuil vienne de vos propres mesures FAR/FRR.</p>
      </Expander>

      <h2>Confidentialité et consentement</h2>
      <Check checked={v.consent} disabled={busy} onChange={(agree) => send('consent', { agree })}>{v.consent_text}</Check>
      <Check checked={v.consent_gemini} disabled={busy || !v.consent} onChange={(gemini) => send('consent', { agree: true, gemini })}>
        J’autorise aussi l’envoi de recadrages de champs à Google Gemini quand l’OCR hésite (uniquement si activé dans les réglages avancés).</Check>
      <button disabled={busy} onClick={() => { setSaved(''); void send('forget') }}>Supprimer mes données maintenant</button>
      <p className="muted" style={{ marginTop: '.6rem' }}>Stockage : {v.store}{v.encrypted && ' (chiffré)'} - images supprimées après traitement, au plus {v.minutes} min.</p>
      {s.use_gemini && !v.consent_gemini && <Alert level="warning">Le secours Gemini est activé mais vous ne l’avez pas autorisé plus haut : il ne sera pas utilisé.</Alert>}

      <h2>Votre CIN</h2>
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

      {v.face?.match && v.poses.length > 0 && (
        <>
          <h2>Test de présence réelle : deux poses de la tête</h2>
          {v.poses.map((p, i) => (
            <section className="card" key={i + p.name}>
              <p>Pose {i + 1} : tournez la tête vers <strong>{p.name}</strong>, puis prenez la photo.</p>
              <Camera label={`Ouvrir la caméra (pose ${i + 1})`} disabled={busy} onShot={(b) => photo(`pose/${i}`, b)} />
              <FilePick label={`photo de la pose ${i + 1}`} accept={IMAGES} hint="...ou téléverser la photo" disabled={busy} onFile={(f) => photo(`pose/${i}`, f)} />
              {p.result && <Alert level={p.result.ok ? 'success' : 'error'}>{p.result.text}</Alert>}
            </section>
          ))}
          <button disabled={busy} onClick={() => send('poses')}>Nouvelles poses au hasard</button>
        </>
      )}

      {v.decision !== null && (
        <>
          <h2>Résultat</h2>
          <Alert level={v.verified ? 'success' : 'warning'}><strong>{v.verified ? 'IDENTITÉ VÉRIFIÉE' : 'IDENTITÉ NON VÉRIFIÉE'}</strong></Alert>
          <Expander title="Détail du résultat"><pre>{JSON.stringify(masked(v.decision), null, 2)}</pre></Expander>
          {!v.verified && <p className="muted">L’identité doit être vérifiée pour créer le dossier : reprenez la photo du visage ou le test de présence ci-dessus.</p>}
          <div className="row">
            {v.verified && <button className="primary" disabled={busy} onClick={next}>Continuer : préparer mon dossier</button>}
            <button disabled={busy} onClick={save}>Enregistrer</button>
          </div>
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
  if (v.confirmed) return 'Données confirmées'
  if (v.fields) return 'Carte lue'
  if (v.ready) return 'Recto et verso reçus'
  const got = [...v.uploaded, ...v.live.captured]
  return got.length ? `${SIDE[got[0]]} reçu` : 'En attente de la carte'
}

/** Panneau sombre : un viseur et une carte spécimen dessinée (données inventées, jamais celles de la personne), puis le nom des champs reconnus, sans leur valeur. */
function Scanner({ v, reading }: { v: IdentityView; reading: boolean }) {
  const { fields } = v
  const name = (label: string) => label.replace(/ \((non lu|!)\)$/, '')
  const got = fields?.filter((f) => f.value).length ?? 0
  return (
    <section className="scanner nuit" aria-label="Lecture de la carte">
      <p className="scan-head"><span>Lecture de la CIN</span><span>{cardState(v, reading)}</span></p>
      <div className={`finder${reading ? ' reading' : ''}${fields ? ' found' : ''}`} aria-hidden="true">
        <div className="specimen-card">
          <svg viewBox="0 0 100 135"><circle cx="50" cy="50" r="22" /><path d="M7 135c0-34 19-52 43-52s43 18 43 52z" /></svg>
          <div>
            <b>Carte d’identité · spécimen</b>
            {[['Nom', 'EXEMPLE'], ['Prénom', 'Prénom'], ['Né(e) le', '01.01.1990'], ['N° de carte', 'A 000000']].map(([k, x]) => <p key={k}><small>{k}</small><span>{x}</span></p>)}
          </div>
          <em>SPÉCIMEN</em><u />
        </div>
        <hr />
      </div>
      <div>
        <h3>Champs reconnus · valeurs masquées</h3>
        <p role="status">{reading ? 'Lecture en cours…' : fields ? `${got} champ(s) sur ${fields.length}` : 'Les champs apparaîtront ici après la lecture, sans leur valeur.'}</p>
        {fields && !reading && <ul className="chips">{fields.map((f) => <li key={f.key}>{name(f.label)} <span>{f.value ? `${HIDDEN} ${f.sure ? '✓ lu' : '! à vérifier'}` : '– non lu'}</span></li>)}</ul>}
      </div>
    </section>
  )
}

function Live({ v, busy, send, stamp }: Part & { stamp: number }) {
  const [cam, setCam] = useState('0')
  const [tick, setTick] = useState(0)
  const { running, side, captured, error } = v.live
  useEffect(() => {
    if (!running) return
    const t = window.setInterval(() => setTick((n) => n + 1), 200)
    return () => clearInterval(t)
  }, [running])
  const start = (s: Side) => send('live', { side: s, source: cam.trim() })
  return (
    <>
      <Text label="Caméra (0 = webcam par défaut)" value={cam} inputMode="numeric" onChange={setCam} />
      {running && side && (
        <div className="live">
          <p role="status">Placez le {SIDE[side].toLowerCase()} de la carte dans le cadre : la photo se prend toute seule.</p>
          {tick > 0 && <img src={`/api/identity/live/frame?${tick}`} alt="Aperçu de la caméra de l’ordinateur" onError={(e) => { e.currentTarget.style.visibility = 'hidden' }} onLoad={(e) => { e.currentTarget.style.visibility = 'visible' }} />}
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
          <p className="muted">Scannez avec l’appareil photo du téléphone. Le téléphone doit être sur le même Wi-Fi (pas en données mobiles, pas sur un réseau invité). Le lien dure 10 minutes et ne vaut que pour cette session.</p>
          <p role="status">Reçu depuis le téléphone : {p.received.length ? p.received.join(', ') : 'rien pour l’instant'}</p>
          {p.card_ready && <Alert>La carte est arrivée. En attente du selfie (facultatif). <button disabled={busy} onClick={() => send('phone-take')}>Continuer sans le selfie</button></Alert>}
        </div>
      )}
      <div style={{ marginTop: '1rem' }}>
        <Expander title="Le téléphone n’arrive pas à ouvrir le lien ?">
          <p>1. Scannez ce code de test. Si le téléphone affiche une coche verte, le réseau est bon et seul le vrai lien pose problème.</p>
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
  // une remarque de lecture cite parfois la valeur lue, entre guillemets
  const note = (t: string) => (shown ? t : t.replace(/'[^']*'|"[^"]*"/g, HIDDEN))
  return (
    <>
      <h2>Vérifiez et corrigez les données</h2>
      {v.flags.map((f) => <Alert key={f} level="warning">{f}</Alert>)}
      {v.mrz && <Alert level={v.mrz.ok ? 'success' : 'warning'}>Chiffres de contrôle MRZ : {v.mrz.ok ? 'tous valides' : `certains échouent (${v.mrz.failed.join(', ')})`}</Alert>}
      <p>Les valeurs sont masquées. Affichez-les, à l’abri des regards, le temps de les comparer à votre carte.</p>
      <button type="button" aria-pressed={shown} onClick={() => setShown(!shown)}>{shown ? 'Masquer les valeurs' : 'Afficher les valeurs pour les vérifier'}</button>
      <form className={shown ? '' : 'masked'} onSubmit={(e) => { e.preventDefault(); setShown(false); void send('confirm', form) }}>
        <div className="grid2" style={{ gap: '0 1.2rem' }}>
          {v.fields!.map((f) => <Text key={f.key} label={f.label} value={form[f.key]} help={f.sure ? note(f.note) || undefined : undefined} warn={f.sure ? undefined : note(f.note)} onChange={(x) => setForm({ ...form, [f.key]: x })} />)}
        </div>
        <button className="primary" disabled={busy}>Confirmer les données</button>
      </form>
      {v.confirmed && <div style={{ marginTop: '1rem' }}><Alert level="success">Données confirmées.</Alert></div>}
    </>
  )
}
