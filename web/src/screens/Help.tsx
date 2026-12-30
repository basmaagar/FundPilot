import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, post, useView } from '../api'
import type { CompareView, HelpView } from '../types'
import { Alert, Expander, Filters, Md, ProgramCard, Text, type Shown } from '../ui'

/** Panneaux d'aide, sous le dossier et sous l'envoi. `version` change quand le profil change : la comparaison est alors relue. */
export default function Help({ version }: { version: string }) {
  const { view: v, error, busy, act, run } = useView<HelpView>('/help')
  const [shown, setShown] = useState<Shown>('all')
  const [q, setQ] = useState('')
  const [cmp, setCmp] = useState<{ version: string; data: CompareView } | null>(null)
  const go = useNavigate()
  const compare = () => { if (cmp?.version !== version) void run(async () => setCmp({ version, data: await call<CompareView>('/help/compare') })) }
  return (
    <section aria-label="Aide" style={{ marginTop: '2.5rem' }}>
      <Expander title="Poser une question">
        <p className="muted">Réponses tirées de la base de connaissances, avec leurs sources. Elles n’ont aucun effet sur l’éligibilité, décidée par le moteur de règles.</p>
        <div aria-live="polite">{v?.messages.map((m, i) => <div key={i} className={`say ${m.role}`}><span className="sr">{m.role === 'user' ? 'Vous : ' : 'FundPilot : '}</span><Md text={m.text} /></div>)}</div>
        <form onSubmit={async (e) => { e.preventDefault(); if (q.trim() && await act(() => post('/help/ask', { question: q }))) setQ('') }}>
          <Text label="Votre question" value={q} placeholder="Par exemple : quels documents faut-il pour Intelaka ?" onChange={setQ} />
          <button disabled={busy || !q.trim()}>{busy ? 'Recherche…' : 'Envoyer'}</button>
        </form>
      </Expander>
      <Expander title="Comparer tous les programmes" onOpen={compare}>
        {!cmp ? <p className="muted" role="status">Comparaison…</p> : (
          <>
            {cmp.version !== version && <p><button disabled={busy} onClick={compare}>Actualiser avec le profil actuel</button></p>}
            <Filters counts={cmp.data.counts} value={shown} onChange={setShown} />
            {cmp.data.programmes.filter((c) => shown === 'all' || c.verdict === shown).map((c) => <ProgramCard key={c.id} card={c} />)}
            <p className="muted">Indications issues d’un vérificateur de règles et d’une base aux sources datées, pas une décision officielle.</p>
          </>
        )}
      </Expander>
      <div style={{ marginTop: '1.5rem' }}>
        <button disabled={busy} onClick={async () => { if (confirm('Recommencer à zéro ? Votre identité, vos réponses, vos pièces et les documents construits seront effacés.') && await run(() => post('/session/reset'))) go('/') }}>Recommencer à zéro</button>
        <p className="muted" style={{ marginTop: '.5rem' }}>Efface toute la session : identité, réponses, pièces et documents construits.</p>
      </div>
      {error && <Alert level="error">{error}</Alert>}
    </section>
  )
}
