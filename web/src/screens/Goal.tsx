import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { post, toNumber, useView } from '../api'
import type { GoalResult, GoalView, Mail, Question } from '../types'
import { Alert, Check, Checks, Expander, Loading, Md, Screen, Select, Tabs, Text } from '../ui'

type L = (fr: string, en: string) => string
type Send = (action: string, data?: Record<string, unknown>) => Promise<boolean>
interface Part { v: GoalView; L: L; send: Send; busy: boolean }

export default function Goal() {
  const { view: v, error, busy, act, run, reload } = useView<GoalView>('/goal')
  const go = useNavigate()
  if (!v) return <Loading error={error} retry={reload} />
  const L: L = (fr, en) => (v.lang === 'fr' ? fr : en)
  const send: Send = (action, data) => act(() => post('/goal', { action, ...data }))
  const part = { v, L, send, busy }
  const result = v.stage === 'result'
  const next = async () => { if (await run(() => post('/goal', { action: 'continue' }))) go('/identite') }

  return (
    <Screen narrow={!result} en={v.lang === 'en'} step={result ? 1 : 0}
      eyebrow={result ? L('Étape II · Piste', 'Step II · Route') : L(`Étape I · Votre objectif · ${v.step + 1} sur 5`, `Step I · Your goal · ${v.step + 1} of 5`)}
      title={result ? L('Vos pistes de financement', 'Your funding routes') : L('Votre projet de financement', 'Your funding project')}
      lede={result ? L('Classées selon ce qui compte pour vous. Chaque chiffre est un plafond issu d’une source datée, jamais une promesse.', 'Ordered by what matters to you. Every figure is a ceiling from a dated source, never a promise.')
        : v.stage === 'goal' ? L('Quelques questions, une à la fois. Nous écartons ce qui ne vous concerne pas, et vous gardez la main à chaque étape.', 'A few questions, one at a time. We rule out what does not apply to you, and you stay in control at every step.') : undefined}>
      <div className="lang" role="group" aria-label="Langue / Language">
        {(['fr', 'en'] as const).map((l) => <button key={l} aria-pressed={v.lang === l} onClick={() => send('lang', { value: l })}>{l.toUpperCase()}</button>)}
      </div>
      {v.goal_label && v.stage !== 'goal' && <p className="muted">{L('Objectif : ', 'Goal: ')}{v.goal_label}{v.to_finance && ` - ${v.to_finance} ${L('à financer', 'to finance')}`}</p>}
      {error && <Alert level="error">{error}</Alert>}
      {v.stage === 'goal' && <Choices {...part} title={L('À quoi sert l’argent ?', 'What is the money for?')} action="choose" two />}
      {v.stage === 'status' && <Choices {...part} title={L('Où en êtes-vous aujourd’hui ?', 'Where are you today?')} action="status" />}
      {v.stage === 'numbers' && <Numbers {...part} />}
      {v.stage === 'priority' && <Choices {...part} title={L('Qu’est-ce qui compte le plus pour vous ?', 'What matters most to you?')} action="criterion"
        note={L('Cela ne change que l’ordre des pistes. Vous pourrez le modifier sur le dernier écran.', 'This only decides the order of the routes. You can change it on the last screen.')} />}
      {v.stage === 'ask' && v.question && <Ask key={v.question.field + v.question.number} {...part} q={v.question} />}
      {result && v.result && <Result {...part} r={v.result} next={next} />}
      <div className="row end">
        {v.can_back && <button disabled={busy} onClick={() => send('back')}>{L('Retour', 'Back')}</button>}
        {v.stage === 'ask' && <button disabled={busy} onClick={() => send('results')}>{L('Voir mes pistes maintenant', 'Show my routes now')}</button>}
        {result && <button disabled={busy} onClick={() => send('restart')}>{L('Recommencer', 'Start again')}</button>}
      </div>
    </Screen>
  )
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

function Numbers({ v, L, send, busy }: Part) {
  const n = v.numbers!
  const show = (x: number | null) => (x === null ? '' : String(x))
  const [f, setF] = useState({ cost: show(n.cost), own: show(n.own), age_co: show(n.age_co), turn: show(n.turn), jobs: show(n.jobs) })
  const field = (k: keyof typeof f, label: string, placeholder: string, whole = true) => {
    const x = toNumber(f[k])
    const bad = Number.isNaN(x) || (whole && x !== null && !Number.isInteger(x))
    return <Text label={label} value={f[k]} placeholder={placeholder} inputMode="decimal" onChange={(t) => setF({ ...f, [k]: t })} warn={bad ? L('Indiquez un nombre exact.', 'Enter an exact number.') : undefined} />
  }
  const nums = Object.fromEntries(Object.entries(f).map(([k, t]) => [k, toNumber(t)]))
  const bad = Object.entries(nums).some(([k, x]) => Number.isNaN(x) || (k !== 'age_co' && x !== null && !Number.isInteger(x)))
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (!bad) void send('numbers', nums) }}>
      <h2>{L('Les chiffres', 'The figures')}</h2>
      <p className="muted">{L('Des montants exacts en MAD, s’il vous plaît : les règles ont des seuils précis, un chiffre approximatif pourrait donner une mauvaise réponse.', 'Exact amounts in MAD, please: the rules have precise limits, so a rough figure could give a wrong answer.')}</p>
      {field('cost', L('Coût total du projet (MAD)', 'Total cost of the project (MAD)'), L('par exemple 1500000', 'for example 1500000'))}
      {field('own', L('Part que vous financez vous-même (MAD)', 'How much of it you will pay yourself (MAD)'), L('0 si rien', '0 if nothing'))}
      {n.company && field('age_co', L('Il y a combien d’années l’entreprise a-t-elle été créée ? (0 si cette année)', 'How many years ago was the company created? (0 if this year)'), L('par exemple 2', 'for example 2'), false)}
      {n.company && field('turn', L('Chiffre d’affaires annuel, hors taxes (MAD)', 'Annual turnover, excluding tax (MAD)'), L('0 si aucun', '0 if none yet'))}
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
            placeholder={L('valeur exacte', 'exact value')} onChange={setText} warn={Number.isNaN(n) ? L('Indiquez un nombre, ou choisissez « Je ne sais pas ».', "Enter a number, or choose 'I do not know'.") : undefined} />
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
  const list = (xs: string[]) => <ul>{xs.map((x) => <li key={x}><Md text={x} /></li>)}</ul>
  return (
    <>
      <fieldset className="radios">
        <legend>{L('Trier par', 'Sorted by')}</legend>
        {r.sort.map((s) => <label key={s.value} className="check"><input type="radio" name="tri" checked={r.crit === s.value} onChange={() => send('sort', { value: s.value })} />{s.label}</label>)}
      </fieldset>
      {!r.lead && <Alert level="error">{L('Aucun programme de la base ne correspond à cet objectif et à vos réponses. Les raisons sont en bas de page.', 'No programme in the knowledge base fits this goal and your answers. The reasons are at the bottom of the page.')}</Alert>}
      {r.lead && (
        <section className="card lead">
          <p><strong>{r.lead.eligible ? L('Meilleure piste pour vous', 'Best fit for you') : L('Meilleure piste possible, une fois les points ouverts confirmés', 'Best possible fit, once the open points are confirmed')} ({crit})</strong></p>
          <h3>{r.lead.name}</h3>
          <p>{r.lead.amount ? <>{L('Jusqu’à ', 'Up to ')}<strong>{r.lead.amount}</strong>{L(`, soit ${r.lead.share} % des ${r.lead.need} dont vous avez besoin`, `, covering ${r.lead.share}% of the ${r.lead.need} you need`)}</>
            : L('Pas une somme forfaitaire : ', 'Not a lump sum: ') + r.lead.how}</p>
          {list(r.lead.reasons)}
        </section>
      )}
      {d && (
        <>
          <h2>{L('Toutes les pistes', 'All routes')}</h2>
          <div className="scroll">
            <table>
              <thead><tr><th>#</th><th>{L('Piste', 'Route')}</th><th className="num">{L('Peut apporter (MAD)', 'Can bring (MAD)')}</th><th>{L('Coût', 'Cost')}</th><th className="num">Documents</th><th>{L('Délai', 'Speed')}</th><th>{L('Statut', 'Status')}</th></tr></thead>
              <tbody>
                {r.routes.map((x, i) => (
                  <tr key={x.name} className={i === r.pick ? 'on' : ''}>
                    <td>{i + 1}</td><td>{x.name}</td><td className="num">{x.amount.replace(' MAD', '')}</td><td>{x.cost}</td><td className="num">{x.docs}</td>
                    <td>{x.days === null ? L('non publié', 'not published') : L(`~${x.days} jours`, `~${x.days} days`)}</td><td>{x.eligible ? L('Vous remplissez les règles', 'You meet the rules') : L('À confirmer', 'Need more info')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Select label={L('Ouvrir une piste', 'Open a route')} value={String(r.pick)} options={r.routes.map((x, i) => ({ value: String(i), label: x.name }))} onChange={(x) => send('pick', { value: Number(x) })} />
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
      <div style={{ marginTop: '1.6rem' }}>{r.excluded.length > 0 && <LeftOut L={L} items={r.excluded} />}</div>
      <p className="muted">{L(`Les chiffres viennent de la base de connaissances datée de FundPilot et sont des plafonds (« jusqu’à »), pas des offres. Les programmes ne sont combinés que là où une source le permet ; pour tout autre couple, demandez à l’organisme avant de compter sur les deux. Dernière vérification des délais et cumuls : ${r.checked_on}.`,
        `Figures come from FundPilot's dated knowledge base and are ceilings ('up to'), not offers. Programmes are combined only where a source says they can be; for any other pair, ask the operator before counting on both. Processing times and combinations last checked: ${r.checked_on}.`)}</p>
    </>
  )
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
