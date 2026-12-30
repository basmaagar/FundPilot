import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import programmes, { type Programme } from 'virtual:programmes'
import { post, toNumber, useView } from '../api'
import type { GoalResult, GoalView, Mail, Preference, Question } from '../types'
import { Alert, Arrivee, Check, Checks, Expander, Filters, KindBadges, KindFilters, Loading, Md, nb, Profile, Screen, readMad, Select, short, Tabs, SourceLink, Text, Verdict, Where, type Shown } from '../ui'

import { Catalogue, Entrees, PanneauEnvies, TITRE, type Envies } from './Choix'

type L = (fr: string, en: string) => string
type Send = (action: string, data?: Record<string, unknown>) => Promise<boolean>
interface Answer { key: string; label: string; value: string; lang: 'fr' | 'en' }
interface Part { v: GoalView; L: L; send: Send; busy: boolean }

export default function Goal() {
  const { view: v, error, busy, act, run, reload } = useView<GoalView>('/goal')
  const go = useNavigate()
  const [told, setTold] = useState<Answer[]>([]) // ce qui a été répondu depuis l'ouverture de la page, pour le panneau de profil
  const [envies, setEnvies] = useState<Envies>({ besoin: '', duree: '' }) // dites sur l'écran Choix, avant les questions
  if (!v) return <Loading error={error} retry={reload} />
  const L: L = (fr, en) => (v.lang === 'fr' ? fr : en)
  const here = v.stage === 'ask' ? v.question?.field ?? '' : v.stage
  // revenir à une question retire sa réponse et les suivantes
  const before = (list: Answer[], key: string) => { const i = list.findIndex((a) => a.key === key); return i < 0 ? list : list.slice(0, i) }
  const known = before(told, here)
  const send: Send = async (action, data) => {
    const said = describe(v, L, action, data)
    const ok = await act(async () => {
      const w = await post<GoalView>('/goal', { action, ...data })
      // le besoin et la durée du Choix rejoignent « Vos préférences », dès que le serveur les accepte : un tri, jamais une règle
      return action === 'numbers' && w.stage === 'priority' && (envies.besoin || envies.duree) ? post<GoalView>('/goal', { action: 'prefer', ...envies }) : w
    })
    if (ok && action === 'prefer') setEnvies((e) => ({ besoin: 'besoin' in data! ? String(data!.besoin) : e.besoin, duree: 'duree' in data! ? String(data!.duree) : e.duree }))
    if (ok && said) setTold([...known, { key: here, lang: v.lang, ...said }])
    if (ok && action === 'restart') { setTold([]); setEnvies({ besoin: '', duree: '' }) }
    return ok
  }
  const rows = [
    ...(v.goal_label && v.stage !== 'goal' ? [{ label: L('Objectif', 'Goal'), value: v.goal_label }] : []),
    ...(v.to_finance && v.stage !== 'goal' ? [{ label: L('À financer', 'To finance'), value: v.to_finance }] : []),
    ...known,
  ]
  const part = { v, L, send, busy }
  const result = v.stage === 'result'
  const pick = async (id: string) => { if (await run(() => post('/programme', { pick: id }))) go('/programme/piste') }
  const next = async () => { if (await run(() => post('/goal', { action: 'continue' }))) go('/identite') }

  return (
    <Screen en={v.lang === 'en'} step={result ? 1 : 0}
      eyebrow={result ? L('Étape 2 · Piste', 'Step 2 · Route') : L(`Étape 1 · Votre objectif · ${v.step + 1} sur 5`, `Step 1 · Your goal · ${v.step + 1} of 5`)}
      title={result ? L('Vos pistes de financement', 'Your funding routes') : v.stage === 'goal' ? TITRE(v.lang === 'en') : L('Votre projet de financement', 'Your funding project')}
      lede={result ? L('Classées selon ce qui compte pour vous. Chaque chiffre est un plafond issu d’une source datée, jamais une promesse.', 'Ordered by what matters to you. Every figure is a ceiling from a dated source, never a promise.')
        : v.stage === 'goal' ? L('Deux entrées possibles. Dans les deux cas, la suite est la même : quelques questions, puis les verdicts.', 'Two ways in. Either way, what follows is the same: a few questions, then the verdicts.') : undefined}>
      <div className="lang" role="group" aria-label="Langue / Language">
        {(['fr', 'en'] as const).map((l) => <button key={l} aria-pressed={v.lang === l} onClick={() => send('lang', { value: l })}>{l.toUpperCase()}</button>)}
      </div>
      {v.stage === 'goal' && <Entrees ici="objectif" en={v.lang === 'en'} />}
      {result && v.goal_label && <Arrivee entree="objectif" nom={v.goal_label} en={v.lang === 'en'} />}
      {result && v.to_finance && <p className="muted">{L('À financer : ', 'To finance: ')}{nb(v.to_finance)}</p>}
      <div className={result ? '' : 'with-arch'}><div>
      {error && <Alert level="error">{error}</Alert>}
      {v.stage === 'goal' && <Choices {...part} title={L('À quoi sert l’argent ?', 'What is the money for?')} action="choose" two />}
      {v.stage === 'status' && <Choices {...part} title={L('Où en êtes-vous aujourd’hui ?', 'Where are you today?')} action="status" />}
      {v.stage === 'numbers' && <Numbers {...part} />}
      {v.stage === 'priority' && <Choices {...part} title={L('Qu’est-ce qui compte le plus pour vous ?', 'What matters most to you?')} action="criterion"
        note={L('Cela ne change que l’ordre des pistes. Vous pourrez le modifier sur le dernier écran.', 'This only decides the order of the routes. You can change it on the last screen.')} />}
      {v.stage === 'priority' && <Prefer {...part} besoin={v.besoin!} duree={v.duree!} />}
      {v.stage === 'ask' && v.question && <Ask key={v.question.field + v.question.number} {...part} q={v.question} />}
      {result && v.result && <Result {...part} r={v.result} next={next} />}
      <div className="row end">
        {v.can_back && <button disabled={busy} onClick={() => send('back')}>{L('Retour', 'Back')}</button>}
        {v.stage === 'ask' && <button disabled={busy} onClick={() => send('results')}>{L('Voir mes pistes maintenant', 'Show my routes now')}</button>}
        {result && <button disabled={busy} onClick={() => send('restart')}>{L('Recommencer', 'Start again')}</button>}
      </div>
      </div>
      {!result && <Profile title={L('Votre profil', 'Your profile')} rows={rows} empty={L('Vos réponses s’affichent ici au fur et à mesure.', 'Your answers appear here as you go.')} />}
      </div>
      {v.stage === 'goal' && (
        <section aria-label={L('Programmes classés', 'Sorted programmes')}>
          <PanneauEnvies envies={envies} onChange={setEnvies} en={v.lang === 'en'} />
          <Catalogue envies={envies} busy={busy} onPick={pick} en={v.lang === 'en'} />
        </section>
      )}
    </Screen>
  )
}

/** La réponse qui vient d'être donnée, en mots. Rien pour les actions qui ne sont pas des réponses. */
function describe(v: GoalView, L: L, action: string, data?: Record<string, unknown>): { label: string; value: string } | null {
  const word = (options: { value: string; label: string }[] | undefined, x: unknown) => options?.find((o) => o.value === x)?.label ?? String(x)
  if (action === 'status') return { label: L('Situation', 'Situation'), value: word(v.options, data!.value) }
  if (action === 'criterion') return { label: L('Ce qui compte le plus', 'What matters most'), value: word(v.options, data!.value) }
  const q = v.question
  if (action !== 'answer' || !q) return null
  const x = data!.value
  const value = data!.skip ? (q.kind === 'multi' ? L('Aucune de ces situations', 'None of these') : L('Je ne sais pas', 'Not sure'))
    : typeof x === 'boolean' ? (x ? L('Oui', 'Yes') : L('Non', 'No')) : Array.isArray(x) ? x.map((o) => word(q.options, o)).join(', ')
      : typeof x === 'number' ? x.toLocaleString(v.lang) + (q.unit === 'money' ? ' MAD' : q.unit === 'percent' ? ' %' : '') : word(q.options, x)
  return { label: q.text, value }
}

function Choices({ v, send, busy, title, action, note, two }: Part & { title: string; action: string; note?: string; two?: boolean }) {
  return (
    <>
      <h2>{title}</h2>
      {note && <p className="muted">{note}</p>}
      <div className={`choices${two ? ' two' : ''}`}>
        {v.options!.map((o) => (
          <button key={o.value} className={`choice${v.current === o.value ? ' on' : ''}`} disabled={busy} onClick={() => send(action, { value: o.value })}><b>{o.label}</b>{o.help && <span>{o.help}</span>}</button>
        ))}
      </div>
    </>
  )
}

/** Préférence facultative, au même endroit que le tri : envoyée dès le choix, sans changer d’écran. */
function Prefer({ L, send, busy, besoin, duree }: Pick<Part, 'L' | 'send' | 'busy'> & { besoin: Preference; duree: Preference }) {
  return (
    <fieldset className="prefer" disabled={busy}>
      <legend>{L('Vos préférences (facultatif)', 'Your preferences (optional)')}</legend>
      <Select label={L('Besoin', 'Need')} empty={L('Peu importe', 'No preference')} value={besoin.value ?? ''} options={besoin.options} onChange={(x) => send('prefer', { besoin: x })} />
      <Select label={L('Quelle durée visez-vous ?', 'What length are you aiming for?')} empty={L('Peu importe', 'No preference')} value={duree.value ?? ''} options={duree.options} onChange={(x) => send('prefer', { duree: x })}
        help={L('Ces durées sont des repères de FundPilot, pas des catégories officielles. Une piste sans durée publiée reste affichée, après celles qui correspondent.', 'These lengths are FundPilot’s own markers, not official categories. A route with no published length stays on screen, after those that match.')} />
      <p className="muted">{L('Une préférence change l’ordre des pistes, jamais votre admissibilité.', 'A preference changes the order of the routes, never your eligibility.')}</p>
    </fieldset>
  )
}

function Numbers({ v, L, send, busy }: Part) {
  const n = v.numbers!
  const show = (x: number | null) => (x === null ? '' : String(x))
  const [f, setF] = useState({ cost: show(n.cost), own: show(n.own), age_co: show(n.age_co), turn: show(n.turn), jobs: show(n.jobs) })
  const [band, setBand] = useState(n.band ?? '')
  const field = (k: keyof typeof f, label: string, placeholder: string, whole = true) => {
    const x = toNumber(f[k])
    const bad = Number.isNaN(x) || (whole && x !== null && !Number.isInteger(x))
    return <Text label={label} value={f[k]} placeholder={placeholder} inputMode="decimal" onChange={(t) => setF({ ...f, [k]: t })} help={whole && k !== 'jobs' ? readMad(x, L('fr', 'en') === 'en') : undefined} warn={bad ? L('Indiquez un nombre exact.', 'Enter an exact number.') : undefined} />
  }
  const nums = Object.fromEntries(Object.entries(f).map(([k, t]) => [k, toNumber(t)]))
  const bad = Object.entries(nums).some(([k, x]) => Number.isNaN(x) || (k !== 'age_co' && x !== null && !Number.isInteger(x)))
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (!bad) void send('numbers', { ...nums, band }) }}>
      <h2>{L('Les chiffres', 'The figures')}</h2>
      <p className="muted">{L('Des montants exacts en MAD, s’il vous plaît : les règles ont des seuils précis, un chiffre approximatif pourrait donner une mauvaise réponse.', 'Exact amounts in MAD, please: the rules have precise limits, so a rough figure could give a wrong answer.')}</p>
      {field('cost', L('Coût total du projet (MAD)', 'Total cost of the project (MAD)'), L('par exemple 1500000', 'for example 1500000'))}
      {field('own', L('Part que vous financez vous-même (MAD)', 'How much of it you will pay yourself (MAD)'), L('0 si rien', '0 if nothing'))}
      {n.company && field('age_co', L('Il y a combien d’années l’entreprise a-t-elle été créée ? (0 si cette année)', 'How many years ago was the company created? (0 if this year)'), L('par exemple 2', 'for example 2'), false)}
      {n.company && field('turn', L('Chiffre d’affaires annuel, hors taxes (MAD)', 'Annual turnover, excluding tax (MAD)'), L('0 si aucun', '0 if none yet'))}
      {n.company && nums.turn === null && <Select label={L('Ou une tranche, si vous n’avez pas le montant exact', 'Or a bracket, if you do not have the exact figure')} empty={L('(je ne sais pas : à confirmer)', '(not known: to be confirmed)')}
        value={band} options={n.bands} onChange={setBand} help={L('Facultatif. À exactement 10, 200 ou 500 MDH, indiquez plutôt le montant.', 'Optional. At exactly 10, 200 or 500 MDH, enter the figure instead.')} />}
      {n.hiring && field('jobs', L('Combien d’emplois stables allez-vous créer ?', 'How many permanent jobs will you create?'), '')}
      <button className="primary" disabled={busy || bad}>{L('Continuer', 'Continue')}</button>
    </form>
  )
}

function Ask({ L, send, busy, q }: Part & { q: Question }) {
  const [text, setText] = useState('')
  const [many, setMany] = useState<string[]>([])
  const reply = (value: unknown) => send('answer', { field: q.field, value })
  const skip = (label: string) => <button type="button" disabled={busy} onClick={() => send('answer', { field: q.field, skip: true })}>{label}</button>
  const n = toNumber(text)
  const notSure = L('Je ne sais pas', 'Not sure')
  return (
    <>
      <div className="metrics">
        <div><b>{q.possible}</b>{L('Programmes encore possibles', 'Programmes still possible')}</div>
        <div><b>{q.excluded.length}</b>{L('Écartés', 'Ruled out')}</div>
      </div>
      <h2>{q.text}</h2>
      <p className="muted">{q.why}</p>
      {q.kind === 'bool' && <div className="row"><button disabled={busy} onClick={() => reply(true)}>{L('Oui', 'Yes')}</button><button disabled={busy} onClick={() => reply(false)}>{L('Non', 'No')}</button>{skip(notSure)}</div>}
      {q.kind === 'enum' && <><div className="choices two">{q.options.map((o) => <button key={o.value} className="choice" disabled={busy} onClick={() => reply(o.value)}>{o.label}</button>)}</div><div className="row">{skip(notSure)}</div></>}
      {q.kind === 'province' && (
        <>
          <Select label={L('Province ou préfecture', 'Province or prefecture')} empty="" value={text} options={q.options} onChange={setText} />
          <div className="row"><button className="primary" disabled={busy || !text} onClick={() => reply(text)}>{L('Continuer', 'Continue')}</button>{skip(notSure)}</div>
        </>
      )}
      {q.kind === 'multi' && (
        <>
          <Checks label={L('Cochez tout ce qui s’applique', 'Select all that apply')} options={q.options} value={many} onChange={setMany} />
          <div className="row"><button className="primary" disabled={busy || !many.length} onClick={() => reply(many)}>{L('Continuer', 'Continue')}</button>{skip(L('Aucune de ces situations', 'None of these'))}</div>
        </>
      )}
      {(q.kind === 'int' || q.kind === 'float') && (
        <form onSubmit={(e) => { e.preventDefault(); if (n !== null && !Number.isNaN(n)) void reply(n) }}>
          <Text label={q.unit === 'money' ? L('Montant (MAD)', 'Amount (MAD)') : q.unit === 'percent' ? L('Pourcentage', 'Percentage') : L('Nombre', 'Number')} value={text} inputMode="decimal"
            placeholder={L('valeur exacte', 'exact value')} onChange={setText} help={q.unit === 'money' ? readMad(n, L('fr', 'en') === 'en') : undefined} warn={Number.isNaN(n) ? L('Indiquez un nombre, ou choisissez « Je ne sais pas ».', "Enter a number, or choose 'I do not know'.") : undefined} />
          <div className="row"><button className="primary" disabled={busy || n === null || Number.isNaN(n)}>{L('Continuer', 'Continue')}</button>{skip(L('Je ne sais pas', 'I do not know'))}</div>
        </form>
      )}
      {q.excluded.length > 0 && <LeftOut L={L} items={q.excluded} />}
    </>
  )
}

function LeftOut({ L, items }: { L: L; items: { name: string; reason: string }[] }) {
  return <Expander title={L(`Écartés (${items.length})`, `Left out (${items.length})`)}><ul>{items.map((e) => <li key={e.name}><strong>{e.name}</strong> : <Md text={e.reason} /></li>)}</ul></Expander>
}

function Result({ L, send, busy, r, next }: Part & { r: GoalResult; next: () => void }) {
  const crit = r.sort.find((s) => s.value === r.crit)!.label.toLowerCase()
  const d = r.detail
  const en = L('fr', 'en') === 'en'
  const [shown, setShown] = useState<Shown>('all')
  const [picked, setKind] = useState('')
  const kind = r.types.some((t) => t.value === picked) ? picked : '' // un type disparu des pistes ne laisse pas un filtre fantôme
  const ofKind = (x: { types: { value: string }[] }) => !kind || x.types.some((t) => t.value === kind)
  const detail = useRef<HTMLHeadingElement>(null)
  const counts = { eligible: r.routes.filter((x) => x.eligible).length, unknown: r.routes.filter((x) => !x.eligible).length, ineligible: r.excluded.length }
  const open = async (i: number) => { if (await send('pick', { value: i })) detail.current?.focus() }
  const list = (xs: string[]) => <ul>{xs.map((x) => <li key={x}><Md text={x} /></li>)}</ul>
  return (
    <>
      <fieldset className="radios">
        <legend>{L('Trier par', 'Sorted by')}</legend>
        {r.sort.map((s) => <label key={s.value} className="check"><input type="radio" name="tri" checked={r.crit === s.value} onChange={() => send('sort', { value: s.value })} />{s.label}</label>)}
      </fieldset>
      <Prefer L={L} send={send} busy={busy} besoin={r.besoin} duree={r.duree} />
      {!r.besoin.matched && <Alert>{L('Aucune piste de ce type ne correspond à votre projet : toutes les pistes sont affichées.', 'No route of this type fits your project: all the routes are shown.')}</Alert>}
      {!r.lead && <Alert level="error">{L('Aucun programme de la base ne correspond à cet objectif et à vos réponses. Les raisons sont sur les cartes ci-dessous.', 'No programme in the knowledge base fits this goal and your answers. The reasons are on the cards below.')}</Alert>}
      {r.lead && (
        <section className="card lead zellige">
          <p><strong>{r.lead.eligible ? L('Meilleure piste pour vous', 'Best fit for you') : L('Meilleure piste possible, une fois les points ouverts confirmés', 'Best possible fit, once the open points are confirmed')} ({crit})</strong></p>
          <h3>{r.lead.name}</h3>
          <p>{r.lead.amount ? <>{L('Jusqu’à ', 'Up to ')}<strong>{nb(r.lead.amount)}</strong>{L(`, soit ${r.lead.share} % des ${nb(r.lead.need)} dont vous avez besoin`, `, covering ${r.lead.share}% of the ${r.lead.need} you need`)}</>
            : L('Pas une somme forfaitaire : ', 'Not a lump sum: ') + r.lead.how}</p>
          {list(r.lead.reasons)}
        </section>
      )}
      <h2>{L('Toutes les pistes', 'All routes')}</h2>
      <Filters counts={counts} value={shown} onChange={setShown} en={en} />
      <KindFilters types={r.types} value={kind} onChange={setKind} en={en} />
      {r.crit === 'speed' && <p className="muted">{L('Les délais annoncés ne mesurent pas tous la même étape : la réponse de Tamwilcom à la banque n’est pas la réponse de la banque à votre demande. Lisez ce que chacun couvre.',
        'Published times do not all measure the same step: Tamwilcom’s answer to the bank is not the bank’s answer to you. Read what each one covers.')}</p>}
      <ul className="routes">
        {r.routes.map((x, i) => {
          const status = x.eligible ? 'eligible' : 'unknown'
          return (shown === 'all' || shown === status) && ofKind(x) && (
            <li key={x.name} className={`tone ${status}${i === r.pick ? ' on' : ''}`}>
              <p><Verdict value={status} en={en} /> <KindBadges types={x.types} en={en} /></p>
              <h3>{x.name}</h3>
              <dl>
                <div><dt>{L('Peut apporter', 'Can bring')}</dt><dd>{nb(x.amount)}</dd></div>
                <div><dt>{L('Coût', 'Cost')}</dt><dd>{x.cost}</dd></div>
                <div><dt>Documents</dt><dd>{x.docs}</dd></div>
                {x.credit && <div><dt>{L('Durée du crédit', 'Credit length')}</dt><dd>{x.duree ?? L('non précisée', 'not stated')}</dd></div>}
                {x.delais.map((t) => <div key={t}><dt>{L('Délai annoncé', 'Published time')}</dt><dd>{t}</dd></div>)}
              </dl>
              <Cite name={x.name} L={L} />
              <button aria-pressed={i === r.pick} disabled={busy} onClick={() => open(i)}>{i === r.pick ? L('Piste ouverte', 'Route open') : L('Ouvrir cette piste', 'Open this route')}<span className="sr"> : {x.name}</span></button>
            </li>
          )
        })}
        {(shown === 'all' || shown === 'ineligible') && r.excluded.filter(ofKind).map((x) => (
          <li key={x.name} className="tone ineligible">
            <p><Verdict value="ineligible" en={en} /> <KindBadges types={x.types} en={en} /></p>
            <h3>{x.name}</h3>
            <p><Md text={x.reason} /></p>
            {x.duree && <dl><div><dt>{L('Durée du crédit', 'Credit length')}</dt><dd>{x.duree}</dd></div></dl>}
            <Cite name={x.name} L={L} />
          </li>
        ))}
      </ul>
      {r.besoin.others > 0 && <button type="button" className="link" disabled={busy} aria-expanded={r.besoin.open} onClick={() => send('prefer', { autres: !r.besoin.open })}>
        {r.besoin.open ? L('Masquer les autres types', 'Hide the other types') : L(`Voir aussi les autres types (${r.besoin.others})`, `See the other types too (${r.besoin.others})`)}</button>}
      {shown !== 'all' && !counts[shown] && <p className="muted">{L('Aucune piste avec ce statut.', 'No route with this status.')}</p>}
      {shown !== 'all' && !!counts[shown] && ![...r.routes.filter((x) => shown === (x.eligible ? 'eligible' : 'unknown')), ...(shown === 'ineligible' ? r.excluded : [])].some(ofKind)
        && <p className="muted">{L('Aucune piste de ce type avec ce statut.', 'No route of this type with this status.')}</p>}
      {d && (
        <>
          <h2 ref={detail} tabIndex={-1}>{L('Piste ouverte : ', 'Open route: ')}{d.name}</h2>
          {d.ou_deposer.map((x) => <p key={x.name}><strong>{L('Où déposer', 'Where to apply')}{d.ou_deposer.length > 1 && ` (${x.name})`} :</strong> <Where place={x.place} en={en} /></p>)}
          <Select label={L('Ouvrir une piste', 'Open a route')} value={String(r.pick)} options={r.routes.map((x, i) => ({ value: String(i), label: short(x.name) }))} onChange={(x) => send('pick', { value: Number(x) })} />
          <Tabs label={d.name} tabs={[
            { name: L('Pourquoi', 'Why'), body: <>{list(d.reasons)}<p className="muted">{L('Coût : ', 'Cost: ')}{d.cost}</p><p className="muted">{L('Délai : ', 'Time: ')}{d.time}</p></> },
            { name: 'Documents', body: <ul>{d.documents.map((x) => <li key={x.label}>{x.label} - <em>{x.tag}</em></li>)}</ul> },
            { name: L('E-mail à moi-même', 'Email to myself'), body: <MailBox key={d.mail.subject + d.mail.body} mail={d.mail} L={L} send={send} busy={busy} /> },
            {
              name: L('Étape suivante', 'Next step'), body: <p>{L('Prochaine étape : vérifier votre identité (CIN et visage, sur cet ordinateur). Vos réponses deviennent votre profil, puis FundPilot prépare les documents Word de cette piste.',
                'Next step: verify your identity (ID card and face, on this computer). Your answers become your profile, then FundPilot prepares the Word documents for this route.')}</p>,
            },
          ]} />
          <button className="primary" disabled={busy} onClick={next}>{L('Continuer : vérifier mon identité', 'Continue: verify my identity')}</button>
        </>
      )}
      <section className="card voies" aria-labelledby="voies">
        <h2 id="voies">{L('Autres voies', 'Other routes')}</h2>
        <p className="muted">{L('Pour information : ce ne sont pas des programmes de la base, et FundPilot ne promet rien et ne recommande aucune plateforme.', 'For information: these are not programmes of the knowledge base. FundPilot promises nothing and recommends no platform.')}</p>
        {r.autres_voies.map((x) => (
          <div key={x.id}>
            <h3>{x.title}</h3>
            <p>{x.text}</p>
            <p className="cite">Source : {x.sources.map((s, i) => <span key={s.url}>{i > 0 && ' · '}<SourceLink source={s} /></span>)}</p>
          </div>
        ))}
      </section>
      <p className="muted">{L(`Les chiffres viennent de la base de connaissances datée de FundPilot et sont des plafonds (« jusqu’à »), pas des offres. Les programmes ne sont combinés que là où une source le permet ; pour tout autre couple, demandez à l’organisme avant de compter sur les deux. Dernière vérification des délais et cumuls : ${r.checked_on}.`,
        `Figures come from FundPilot's dated knowledge base and are ceilings ('up to'), not offers. Programmes are combined only where a source says they can be; for any other pair, ask the operator before counting on both. Processing times and combinations last checked: ${r.checked_on}.`)}</p>
    </>
  )
}

/** Une piste seule ou combinée (« A + B ») : la première source de chaque programme, tirée de la base. */
function Cite({ name, L }: { name: string; L: L }) {
  const find = (n: string) => programmes.find((p) => p.name === n || p.name_en === n)
  const whole = find(name)
  const found = whole ? [whole] : name.split(' + ').map(find).filter((p): p is Programme => !!p)
  return <p className="cite">Source : {found.length ? found.map((p, i) => <span key={p.id}>{i > 0 && ' · '}<a href={p.source.url} target="_blank" rel="noreferrer">{L(p.source.title, p.source.title_en)}</a>, {L(p.source.date, p.source.date_en)}</span>) : L('non trouvée dans la base', 'not found in the knowledge base')}</p>
}

function MailBox({ mail, L, send, busy }: { mail: Mail; L: L; send: Send; busy: boolean }) {
  const [body, setBody] = useState(mail.body)
  const [to, setTo] = useState('')
  const [agree, setAgree] = useState(false)
  const download = () => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([body], { type: 'text/plain;charset=utf-8' }))
    a.download = 'fundpilot_piste.txt'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  }
  const label: Record<string, string> = { queued: L('En file : n8n va l’envoyer.', 'Queued: n8n is sending it.'), sent: L('Envoyé.', 'Sent.'), failed: L('Échec de l’envoi.', 'Sending failed.'), created: L('Préparation...', 'Preparing...') }
  return (
    <>
      <Text label={L('Objet', 'Subject')} value={mail.subject} readOnly onChange={() => undefined} />
      <Text label="Message" value={body} rows={12} onChange={setBody} />
      <button type="button" onClick={download}>{L('Télécharger en fichier texte', 'Download as a text file')}</button>
      {!mail.enabled ? <p className="muted" style={{ marginTop: '.8rem' }}>{L('L’envoi par e-mail n’est pas configuré (n8n). Utilisez le téléchargement ci-dessus.', 'Email sending is not set up (n8n). Use the download above.')}</p> : (
        <form style={{ marginTop: '1rem' }} onSubmit={(e) => { e.preventDefault(); void send('mail', { to, body, agree }) }}>
          <Text label={L('Votre adresse e-mail', 'Your email address')} type="email" value={to} placeholder="vous@exemple.com" onChange={setTo} />
          <Check checked={agree} onChange={setAgree}>{L('J’envoie ce message à cette adresse, la mienne. Il ne contient aucune donnée d’identité.', 'I am sending this message to this address, which is mine. It contains no identity data.')}</Check>
          <button className="primary" disabled={busy || !to || !agree}>{L('Envoyer', 'Send')}</button>
        </form>
      )}
      {mail.status && (
        <Alert>
          {label[mail.status] ?? L('Statut inconnu.', 'Unknown status.')}{mail.detail && ` (${mail.detail})`}
          {(mail.status === 'queued' || mail.status === 'created') && <> <button className="link" disabled={busy} onClick={() => send('refresh')}>{L('Actualiser le statut', 'Refresh status')}</button></>}
        </Alert>
      )}
    </>
  )
}
