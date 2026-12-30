import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { toNumber } from './api'
import type { Card, Group, Kind, Level, Place, Rule, Source, Value } from './types'

export const STEPS = ['Choix', 'Piste', 'Identité', 'Dossier', 'Envoi']

/** Logo « khatam » : deux carrés superposés, l'un tourné de 45°, un point au centre. */
export function Khatam() {
  return (
    <svg className="khatam" viewBox="0 0 32 32" aria-hidden="true">
      <g fill="none" stroke="var(--majorelle)" strokeWidth="1.8"><rect x="7" y="7" width="18" height="18" /><rect x="7" y="7" width="18" height="18" transform="rotate(45 16 16)" /></g>
      <circle cx="16" cy="16" r="2.8" fill="var(--safran)" />
    </svg>
  )
}

export function Stepper({ step, en }: { step: number; en?: boolean }) {
  const names = en ? ['Choice', 'Route', 'Identity', 'File', 'Submission'] : STEPS
  return (
    <ol className="steps" aria-label={en ? 'Steps' : 'Étapes'}>
      {names.map((n, i) => (
        <li key={n} className={i < step ? 'done' : i === step ? 'now' : ''} aria-current={i === step ? 'step' : undefined}><i aria-hidden="true">{i < step ? '✓' : i + 1}</i>{n}{i < step && <span className="sr">{en ? ' (done)' : ' (faite)'}</span>}</li>
      ))}
    </ol>
  )
}

/** Un écran : barre d'étapes, titre (qui reçoit le focus à l'arrivée), introduction. */
export function Screen({ step, eyebrow, title, lede, narrow, en, children }:
  { step: number; eyebrow: string; title: string; lede?: string; narrow?: boolean; en?: boolean; children: ReactNode }) {
  const h = useRef<HTMLHeadingElement>(null)
  useEffect(() => { document.title = `${title} - FundPilot`; h.current?.focus({ preventScroll: true }); window.scrollTo(0, 0) }, [title])
  return (
    <main id="contenu" className={narrow ? 'narrow' : ''} lang={en ? 'en' : 'fr'}>
      <Stepper step={step} en={en} />
      <p className="eyebrow">{eyebrow}</p>
      <h1 ref={h} tabIndex={-1}>{title}</h1>
      {lede && <p className="lede">{lede}</p>}
      {children}
    </main>
  )
}

/** En haut de la Piste : d'où l'on vient (étape Choix), et à quoi sert cet écran selon l'entrée choisie. */
export function Arrivee({ entree, nom, en }: { entree: 'programme' | 'objectif'; nom: string; en?: boolean }) {
  const par = entree === 'programme'
  return (
    <>
      <p className="arrivee"><strong>{en ? 'You come from the Choice step' : 'Vous arrivez de l’étape Choix'}</strong> · <span>{en ? `${par ? 'programme' : 'goal'} “${nom}”` : `${entree} «\u00a0${nom}\u00a0»`}</span></p>
      <p className="reperes"><strong>{en ? 'Where are you?' : 'Où en êtes-vous ?'}</strong>{' '}
        {en ? 'The route comes after the choice. With a programme chosen, it asks only that programme’s questions and gives its verdict. With a goal, it compares several programmes for your profile. Your identity comes next.'
          : 'La piste vient après le choix. Avec un programme choisi, elle ne pose que ses questions et donne son verdict. Avec un objectif, elle compare plusieurs programmes pour votre profil. Ensuite vient l’identité.'}</p>
    </>
  )
}

export function Alert({ level = 'info', children }: { level?: Level; children: ReactNode }) {
  return <div className={`alert ${level}`} role={level === 'error' ? 'alert' : 'status'}>{children}</div>
}

export function Loading({ error, retry }: { error: string; retry: () => void }) {
  if (error) return <main id="contenu"><Alert level="error">{error}</Alert><button onClick={retry}>Réessayer</button></main>
  return <main id="contenu" aria-busy="true"><p className="loading" role="status">Chargement…</p></main>
}

export function Expander({ title, open, children, onOpen, tone }: { title: ReactNode; open?: boolean; children: ReactNode; onOpen?: () => void; tone?: string }) {
  return (
    <details className={tone && `tone ${tone}`} open={open} onToggle={(e) => { if (e.currentTarget.open) onOpen?.() }}>
      <summary>{title}</summary>
      <div className="inside">{children}</div>
    </details>
  )
}

export function Progress({ ratio, text }: { ratio: number; text: string }) {
  return (
    <div className="progress">
      <span>{text}</span>
      <div role="progressbar" aria-label={text} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio * 100)}><b style={{ width: `${Math.round(ratio * 100)}%` }} /></div>
    </div>
  )
}

export function Tabs({ tabs, label }: { tabs: { name: string; body: ReactNode }[]; label: string }) {
  const [on, setOn] = useState(0)
  const id = useId()
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const go = (i: number) => { const n = (i + tabs.length) % tabs.length; setOn(n); refs.current[n]?.focus() }
  return (
    <div className="tabs">
      <div role="tablist" aria-label={label}>
        {tabs.map((t, i) => (
          <button key={t.name} ref={(e) => { refs.current[i] = e }} type="button" role="tab" id={`${id}t${i}`} aria-controls={`${id}p${i}`} aria-selected={on === i}
            tabIndex={on === i ? 0 : -1} onClick={() => setOn(i)}
            onKeyDown={(e) => { if (e.key === 'ArrowRight') go(i + 1); if (e.key === 'ArrowLeft') go(i - 1) }}>{t.name}</button>
        ))}
      </div>
      {tabs.map((t, i) => <div key={t.name} role="tabpanel" id={`${id}p${i}`} aria-labelledby={`${id}t${i}`} hidden={on !== i}>{on === i && t.body}</div>)}
    </div>
  )
}

/** Un montant ne se coupe pas entre deux lignes. Pour l'affichage seulement : jamais sur une valeur renvoyée au serveur. */
export const nb = (text: string) => text.replace(/(\d) (?=\d{3}(?!\d))/g, '$1\u00a0').replace(/(\d) (?=(?:MAD|MDH)\b)/g, '$1\u00a0')

/** Le peu de Markdown des textes de l'application : gras, italique, code, liens http(s). Jamais de HTML brut. */
export function Md({ text }: { text: string }) {
  const parts = nb(text).split(/(\*\*[^*]+\*\*|\*[^*\n]+\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g)
  return (
    <>
      {parts.map((p, i) => {
        const link = /^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/.exec(p)
        if (link) return <a key={i} href={link[2]} target="_blank" rel="noreferrer">{link[1]}</a>
        if (/^\*\*.+\*\*$/.test(p)) return <strong key={i}>{p.slice(2, -2)}</strong>
        if (/^\*.+\*$/.test(p)) return <em key={i}>{p.slice(1, -1)}</em>
        if (/^`.+`$/.test(p)) return <code key={i}>{p.slice(1, -1)}</code>
        return p
      })}
    </>
  )
}

export function Text({ label, value, onChange, help, rows, warn, ...rest }: {
  label: string; value: string; onChange: (v: string) => void; help?: string; rows?: number; warn?: string; placeholder?: string; type?: string
  inputMode?: 'decimal' | 'numeric'; disabled?: boolean; onBlur?: () => void; autoComplete?: string; readOnly?: boolean
}) {
  const id = useId()
  const props = { id, value, 'aria-describedby': help || warn ? id + 'h' : undefined, autoComplete: 'off', ...rest }
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {rows ? <textarea rows={rows} {...props} onChange={(e) => onChange(e.target.value)} /> : <input {...props} onChange={(e) => onChange(e.target.value)} />}
      {(warn || help) && <small id={id + 'h'} className={warn ? 'warn' : ''}>{warn || help}</small>}
    </div>
  )
}

export function Select({ label, value, options, onChange, help, empty }:
  { label: string; value: string; options: { value: string; label: string }[]; onChange: (v: string) => void; help?: string; empty?: string }) {
  const id = useId()
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {empty !== undefined && <option value="">{empty}</option>}
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {help && <small>{help}</small>}
    </div>
  )
}

/** Un nom de programme pour une liste déroulante : trop long, il perd sa précision entre parenthèses ou après « - ». Le nom complet est écrit sur l'écran. */
export const short = (name: string) => name.split(' + ').map((n) => (n.length > 34 ? n.replace(/ (\(|- ).*$/, '') : n)).join(' + ')

export function Check({ checked, onChange, disabled, children }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; children: ReactNode }) {
  return <label className="check"><input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} /><span>{children}</span></label>
}

export function Checks({ label, options, value, onChange }: { label: string; options: { value: string; label: string }[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <fieldset className="field checks">
      <legend>{label}</legend>
      {options.map((o) => (
        <Check key={o.value} checked={value.includes(o.value)} onChange={(on) => onChange(options.map((x) => x.value).filter((x) => (x === o.value ? on : value.includes(x))))}>{o.label}</Check>
      ))}
    </fieldset>
  )
}

export function FilePick({ label, accept, hint, onFile, disabled, done }:
  { label: string; accept: string; hint: string; onFile: (f: File) => void; disabled?: boolean; done?: string }) {
  const [over, setOver] = useState(false)
  const id = useId()
  return (
    <div className={`drop${over ? ' over' : ''}${disabled ? ' off' : ''}`} onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); const f = e.dataTransfer.files[0]; if (f && !disabled) onFile(f) }}>
      <input id={id} type="file" accept={accept} disabled={disabled} aria-describedby={id + 'h'}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onFile(f) }} />
      <label htmlFor={id}><b>{done ? 'Remplacer le fichier' : 'Choisir un fichier'}</b><span className="sr"> : {label}</span></label>
      <small id={id + 'h'}>{done ? `✓ ${done}` : hint}</small>
    </div>
  )
}

/** La webcam du navigateur. L'aperçu est en miroir, la photo envoyée ne l'est pas : la gauche reste la gauche. */
export function Camera({ label, onShot, disabled }: { label: string; onShot: (b: Blob) => void; disabled?: boolean }) {
  const video = useRef<HTMLVideoElement>(null)
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (video.current) video.current.srcObject = stream
    return () => stream?.getTracks().forEach((t) => t.stop())
  }, [stream])
  const open = async () => {
    setError('')
    try {
      setStream(await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 1280 } }, audio: false }))
    } catch {
      setError('La caméra n’est pas accessible. Autorisez-la dans le navigateur, fermez les autres applications qui l’utilisent, ou téléversez une photo.')
    }
  }
  const shoot = () => {
    const v = video.current
    if (!v?.videoWidth) return
    const c = document.createElement('canvas')
    c.width = v.videoWidth; c.height = v.videoHeight
    c.getContext('2d')!.drawImage(v, 0, 0)
    c.toBlob((b) => { if (b) { setStream(null); onShot(b) } }, 'image/jpeg', 0.95)
  }
  return (
    <div className="camera">
      {stream && <video ref={video} autoPlay playsInline muted aria-label={`Aperçu de la caméra : ${label}`} />}
      <div className="row">
        {!stream && <button type="button" onClick={open} disabled={disabled}>{label}</button>}
        {stream && <button type="button" className="primary" onClick={shoot}>Prendre la photo</button>}
        {stream && <button type="button" onClick={() => setStream(null)}>Fermer la caméra</button>}
      </div>
      {error && <Alert level="error">{error}</Alert>}
    </div>
  )
}

// ------------------------------------------------------------------ formulaire de profil
/** Un nombre valide part tout de suite ; un champ vidé reprend sa dernière valeur (comme le formulaire d'origine, il n'efface rien). */
/** Un montant relu à voix haute : « = 10 000 000 MAD, soit 10 MDH ». Un petit montant fait demander si la personne pensait en MDH. */
export function readMad(n: number | null, en = false) {
  if (n === null || Number.isNaN(n) || n === 0) return undefined
  const f = (x: number) => x.toLocaleString(en ? 'en-US' : 'fr-FR', { maximumFractionDigits: 6 })
  if (n < 1000) return en ? `= ${f(n)} MAD. Enter dirhams, not millions: 1 MDH = 1,000,000.` : `= ${f(n)} MAD. Saisissez des dirhams, pas des millions : 1 MDH = 1 000 000.`
  return `= ${f(n)} MAD${n >= 100000 ? (en ? `, i.e. ${f(n / 1e6)} MDH` : `, soit ${f(n / 1e6)} MDH`) : ''}`
}

function NumberInput({ label, whole, mad, value, commit }: { label: string; whole: boolean; mad: boolean; value: number | null; commit: (v: number) => void }) {
  const shown = value === null ? '' : String(value).replace('.', ',')
  const [text, setText] = useState(shown)
  const typing = useRef(false)
  useEffect(() => { if (!typing.current) setText(shown) }, [shown])
  const ok = (n: number | null) => n === null || (!Number.isNaN(n) && (!whole || Number.isInteger(n)))
  return <Text label={label} value={text} inputMode="decimal" help={mad ? readMad(toNumber(text)) : undefined} warn={ok(toNumber(text)) ? undefined : whole ? 'Un nombre entier est attendu.' : 'Un nombre est attendu.'}
    onChange={(t) => { typing.current = true; setText(t); const n = toNumber(t); if (n !== null && ok(n)) commit(n) }}
    onBlur={() => { typing.current = false; if (text.trim() === '') setText(shown) }} />
}

export function ProfileFields({ groups, values, onChange }: { groups: Group[]; values: Record<string, Value>; onChange: (key: string, v: Value) => void }) {
  const NA = '(non renseigné)'
  return (
    <>
      {groups.map((g) => (
        <section key={g.label}>
          <h4>{g.label}</h4>
          <div className="grid3">
            {g.fields.map((f) => {
              const v = f.key in values ? values[f.key] : f.value
              if (f.kind === 'int' || f.kind === 'float') return <NumberInput key={f.key} label={f.label} whole={f.kind === 'int'} mad={f.unit === 'mad'} value={v as number | null} commit={(x) => onChange(f.key, x)} />
              if (f.kind === 'multi') return <Checks key={f.key} label={f.label} options={f.options} value={(v as string[]) ?? []} onChange={(x) => onChange(f.key, x)} />
              if (f.kind === 'bool') return <Select key={f.key} label={f.label} empty={NA} value={v === null ? '' : v ? 'oui' : 'non'}
                options={[{ value: 'oui', label: 'Oui' }, { value: 'non', label: 'Non' }]} onChange={(x) => onChange(f.key, x === '' ? null : x === 'oui')} />
              return <Select key={f.key} label={f.label} empty={NA} value={(v as string) ?? ''} options={f.options} onChange={(x) => onChange(f.key, x || null)} />
            })}
          </div>
        </section>
      ))}
    </>
  )
}

// ------------------------------------------------------------------ fiche d'un programme
export const ICON = { eligible: '✓', unknown: '?', ineligible: '✕' } as const
const STATUS = { eligible: ['Admissible', 'Eligible'], unknown: ['À vérifier', 'To be checked'], ineligible: ['Non admissible', 'Not eligible'] } as const

/** Le statut rendu par le moteur de règles : un signe et un mot, jamais la couleur seule. */
export function Verdict({ value, en }: { value: keyof typeof STATUS; en?: boolean }) {
  return <span className={`badge ${value}`}><span aria-hidden="true">{ICON[value]}</span> {STATUS[value][en ? 1 : 0]}</span>
}

/** Un dessin par type de financement ; le mot est toujours écrit à côté. */
const KIND: Record<string, string> = {
  pret: 'M2 5h9M8 2l3 3-3 3M14 11H5M8 8l-3 3 3 3',
  garantie: 'M8 1.5 13.5 4v4c0 3.2-2.3 5.4-5.5 6.5C4.8 13.4 2.5 11.2 2.5 8V4zM5.5 8l2 2 3.2-3.6',
  subvention: 'M2 6h12v8.5H2zM1.5 3.5h13V6h-13zM8 3.5v11M8 3.5C6 .8 3.6 1.6 4.8 3.5M8 3.5c2-2.7 4.4-1.9 3.2 0',
  pret_honneur: 'M8 14S2 10.4 2 6.2C2 2.6 6.6 2 8 5c1.4-3 6-2.4 6 1.2C14 10.4 8 14 8 14z',
  fonds_propres: 'M8 8V1.5A6.5 6.5 0 1 0 14.5 8zM10.5 1.8a6.5 6.5 0 0 1 3.7 3.7h-3.7z',
  concours: 'M4.5 2h7v4a3.5 3.5 0 0 1-7 0zM4.5 3.5H2c0 2.4 1 3.5 2.7 3.5M11.5 3.5H14C14 5.9 13 7 11.3 7M8 9.5V12M5 14h6',
  appui_non_financier: 'M2 2.5h12v8H8l-3.5 3.5v-3.5H2zM5 5.5h6M5 7.8h4',
}

export function KindIcon({ value }: { value: string }) {
  return <svg className="kind" viewBox="0 0 16 16" aria-hidden="true"><path d={KIND[value] ?? 'M8 2v12M2 8h12'} /></svg>
}

/** Type de financement, lu dans la fiche. Le sens est dans le mot, jamais dans la couleur ; une fiche sans type sourcé le dit. */
export function KindBadges({ types, en }: { types: Kind[]; en?: boolean }) {
  if (!types.length) return <span className="badge type">{en ? 'Type not stated' : 'Type non précisé'}</span>
  return <>{types.map((t) => <span key={t.value} className="badge type"><KindIcon value={t.value} /> {t.label}</span>)}</>
}

export function SourceLink({ source }: { source: Source }) {
  return <><a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>, {source.date}</>
}

/** Où déposer la demande, avec sa source, ou « non précisé ». */
export function Where({ place, en }: { place: Place; en?: boolean }) {
  return place ? <>{place.text} <small className="cite">(Source : <SourceLink source={place.source} />)</small></> : <>{en ? 'not stated' : 'non précisé'}</>
}

/** Filtre par type : seulement les types présents, avec leur nombre. */
export function KindFilters({ types, value, onChange, en }: { types: (Kind & { count: number })[]; value: string; onChange: (v: string) => void; en?: boolean }) {
  if (!types.length) return null
  return (
    <div className="filters" role="group" aria-label={en ? 'Filter by type of funding' : 'Filtrer par type de financement'}>
      <button type="button" aria-pressed={!value} onClick={() => onChange('')}>{en ? 'All types' : 'Tous les types'}</button>
      {types.map((t) => <button key={t.value} type="button" aria-pressed={value === t.value} onClick={() => onChange(t.value)}><KindIcon value={t.value} /> {t.label} ({t.count})</button>)}
    </div>
  )
}

/** Une carte dessinée, marquée « SPÉCIMEN » : données inventées, écrites ici, jamais celles de la personne. Décorative. */
export function SpecimenCIN() {
  return (
    <div className="specimen-card" aria-hidden="true">
      <svg viewBox="0 0 62 76"><circle cx="31" cy="26" r="12" /><path d="M11 76V68a20 20 0 0 1 40 0v8z" /></svg>
      <b>Carte d’identité · spécimen</b>
      {[['Nom', 'EXEMPLE'], ['Prénom', 'Prénom'], ['Né(e) le', '01.01.1990'], ['N° de carte', 'A 000000']].map(([k, x]) => <p key={k}><small>{k}</small><span>{x}</span></p>)}
      <em>SPÉCIMEN</em><u />
    </div>
  )
}

/** Le viseur : la carte spécimen, quatre coins et un trait de balayage qui monte et descend. */
export function Viseur() {
  return <div className="viseur" aria-hidden="true"><SpecimenCIN /><hr /></div>
}

export type Shown = 'all' | keyof typeof STATUS

/** Filtre par statut. Le compte de chaque statut est écrit sur son bouton. */
export function Filters({ counts, value, onChange, en }: { counts: Record<keyof typeof STATUS, number>; value: Shown; onChange: (v: Shown) => void; en?: boolean }) {
  const total = counts.eligible + counts.unknown + counts.ineligible
  return (
    <div className="filters" role="group" aria-label={en ? 'Filter by status' : 'Filtrer par statut'}>
      <button type="button" aria-pressed={value === 'all'} onClick={() => onChange('all')}>{en ? 'All' : 'Tout'} ({total})</button>
      {(['eligible', 'unknown', 'ineligible'] as const).map((s) => <button key={s} type="button" aria-pressed={value === s} onClick={() => onChange(s)}><span aria-hidden="true">{ICON[s]}</span> {STATUS[s][en ? 1 : 0]} ({counts[s]})</button>)}
    </div>
  )
}

/** Panneau en arche : le profil qui se construit, réponse après réponse. */
export function Profile({ title, rows, empty, children }: { title: string; rows: { label: string; value: string; lang?: string }[]; empty: string; children?: ReactNode }) {
  return (
    <aside className="arch profile" aria-label={title}>
      <Khatam />
      <h2>{title}</h2>
      {rows.length ? <dl>{rows.map((r) => <div key={r.label} lang={r.lang}><dt>{r.label}</dt><dd>{r.value}</dd></div>)}</dl> : <p className="muted">{empty}</p>}
      {children}
    </aside>
  )
}

/** Interrupteur : le mot « Oui » ou « Non » suit la position. */
export function Switch({ on, onChange, disabled, label, children }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string; children: ReactNode }) {
  return <button type="button" role="switch" className="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}><i aria-hidden="true" /><span>{children} : {on ? 'oui' : 'non'}</span></button>
}

function Rules({ title, items }: { title: string; items: Rule[] }) {
  if (!items.length) return null
  return (
    <>
      <h4>{title}</h4>
      <ul>{items.map((r) => <li key={r.text}><Md text={r.text} />{r.check && <em> (à vérifier : {r.check})</em>}{r.needs.length > 0 && ` - il faut : ${r.needs.join(', ')}`}</li>)}</ul>
    </>
  )
}

export function ProgramCard({ card, open }: { card: Card; open?: boolean }) {
  return (
    <Expander open={open} title={<><Verdict value={card.verdict} /> {card.name} <small>· {card.verification.label}</small>{card.sources[0] && <small className="cite">Source : {card.sources[0].title}, {card.sources[0].date}</small>}</>} tone={card.verdict}>
      <p><KindBadges types={card.types} />{card.type_note && <span className="muted"> {card.type_note}</span>}</p>
      {card.credit && <p>Durée du crédit : {card.duree ?? 'non précisée'}</p>}
      <p>{card.summary}</p>
      {card.verification.official ? <p className="muted">{card.verification.notes}</p> : <Alert level="warning">{card.verification.notes}</Alert>}
      <ul>{card.terms.map((t) => <li key={t}><Md text={t} /></li>)}</ul>
      {card.benefits.map((b) => <Alert key={b} level="success">Vous concerne : {b}</Alert>)}
      <Rules title="Conditions non remplies" items={card.unmet} />
      <Rules title="Encore à confirmer" items={card.unknown} />
      <Rules title="Conditions remplies" items={card.met} />
      {card.soft.map((s) => <p key={s} className="muted">{s}</p>)}
      <h4>Documents {card.documents_published ? '(liste officielle)' : '(pas de liste officielle complète : documents rapportés et usuels, à confirmer auprès de l’organisme)'}</h4>
      <ul>{card.documents.map((d) => <li key={d.label}>{d.label} [{d.tag}]</li>)}</ul>
      <p><strong>Où déposer :</strong> <Where place={card.ou_deposer} /></p>
      <p className="muted">Candidater : {card.how_to_apply}</p>
      <p className="muted">{card.website}{card.phone && ` | ${card.phone}`} | Échéance : {card.deadline}</p>
      <p className="muted">Sources : {card.sources.map((s, i) => <span key={s.url + i}>{i > 0 && ' · '}<a href={s.url} target="_blank" rel="noreferrer">{s.title}</a> ({s.reliability}, {s.date})</span>)} | dernière vérification {card.last_checked}</p>
    </Expander>
  )
}
