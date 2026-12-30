import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { post, useView } from '../api'
import type { Field, ProgrammeView, Value } from '../types'
import { Alert, Loading, Md, Profile, ProfileFields, ProgramCard, Progress, Screen, Select, short, Verdict } from '../ui'

export default function Programme() {
  const { view: v, error, act, run, reload } = useView<ProgrammeView>('/programme')
  const go = useNavigate()
  const waiting = useRef<Record<string, Value>>({})
  const timer = useRef(0)
  const flush = () => {
    clearTimeout(timer.current)
    const values = waiting.current
    waiting.current = {}
    return Object.keys(values).length ? act(() => post('/programme', { values })) : Promise.resolve(true)
  }
  const last = useRef(flush)
  last.current = flush
  useEffect(() => () => { void last.current() }, []) // quitter l'écran n'oublie pas la dernière saisie
  if (!v) return <Loading error={error} retry={reload} />

  const change = (key: string, value: Value) => {
    waiting.current[key] = value
    clearTimeout(timer.current)
    timer.current = window.setTimeout(flush, typeof value === 'number' ? 500 : 0)
  }
  const pick = async (id: string) => { await flush(); await act(() => post('/programme', { pick: id })) }
  const next = async () => { if (await flush() && await run(() => post('/programme/continue'))) go('/identite') }

  const show = (f: Field) => {
    const word = (x: unknown) => f.options.find((o) => o.value === x)?.label ?? String(x)
    return Array.isArray(f.value) ? f.value.map(word).join(', ') : typeof f.value === 'boolean' ? (f.value ? 'Oui' : 'Non') : typeof f.value === 'number' ? f.unit === 'mad' ? `${f.value.toLocaleString('fr-FR')} MAD` : String(f.value).replace('.', ',') : f.value === null ? '' : word(f.value)
  }
  const rows = v.groups.flatMap((g) => g.fields).map((f) => ({ label: f.label, value: show(f) })).filter((r) => r.value)

  return (
    <Screen step={0} eyebrow="Étape 1 · Votre programme" title="Quel programme visez-vous ?"
      lede="Choisissez-le dans la liste. Quelques questions, uniquement celles que ses règles exigent, disent si vous y avez droit.">
      <div className="with-arch"><div>
      <Select label="Programme" value={v.pick} options={v.programmes.map((p) => ({ value: p.id, label: short(p.name) }))} onChange={pick} />
      <section className="card">
        <p><strong>{v.intro.name}</strong></p>
        <p>{v.intro.summary}</p>
        <ul>{v.intro.terms.map((t) => <li key={t}><Md text={t} /></li>)}</ul>
        {v.intro.documents.length > 0 && <p className="muted">Pièces généralement demandées : {v.intro.documents.join(', ')}{v.intro.more_documents && ' …'}</p>}
      </section>
      <h2>Votre situation</h2>
      {v.total > 0 ? (
        <>
          <p className="muted">Seules les informations que les règles de ce programme exigent vous sont demandées. Vous pouvez modifier une réponse à tout moment.</p>
          <Progress ratio={v.done / v.total} text={`${v.done} réponse(s) sur ${v.total}`} />
          <ProfileFields key={v.pick} groups={v.groups} values={{}} onChange={change} />
        </>
      ) : <p className="muted">Aucune autre information n’est nécessaire pour évaluer ce programme.</p>}
      {error && <Alert level="error">{error}</Alert>}
      </div>
      <Profile title="Votre profil" rows={rows} empty="Vos réponses s’affichent ici au fur et à mesure.">
        <p className="muted">{v.done} réponse(s) sur {v.total}</p>
      </Profile>
      </div>
      <div aria-live="polite">
        <h2>Verdict : <Verdict value={v.verdict} /></h2>
      </div>
      <ProgramCard key={v.pick + v.verdict} card={v.card} open={v.verdict === 'eligible'} />
      <p className="muted">Indication issue d’un vérificateur de règles et d’une base aux sources datées, pas une décision officielle.</p>
      {v.verdict === 'ineligible' && <Alert level="warning">Selon les règles publiées, vous ne remplissez pas les conditions de ce programme. Choisissez-en un autre, ou laissez FundPilot chercher la meilleure piste.</Alert>}
      {v.verdict !== 'ineligible' && !v.has_dossier && <Alert>FundPilot ne rédige pas encore les documents de ce programme. Vous pouvez en choisir un autre.</Alert>}
      {v.verdict === 'unknown' && v.has_dossier && <p className="muted">Certains points restent à confirmer : le dossier les signalera. Vous pouvez continuer.</p>}
      <div className="row end">
        <button onClick={() => go('/')}>Retour à l’accueil</button>
        {v.verdict === 'ineligible' && <button onClick={() => go('/objectif')}>Trouver la meilleure piste</button>}
        {v.verdict !== 'ineligible' && v.has_dossier && <button className="primary" onClick={next}>Continuer : vérifier mon identité</button>}
      </div>
    </Screen>
  )
}
