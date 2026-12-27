import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, post, useView } from '../api'
import type { CompareView, HelpView } from '../types'
import { Alert, Expander, Md, ProgramCard, Text } from '../ui'

/** Panneaux d'aide, sous le dossier et sous l'envoi. `version` change quand le profil change : la comparaison est alors relue. */
export default function Help({ version }: { version: string }) {
  const { view: v, error, busy, act, run } = useView<HelpView>('/help')
  const [q, setQ] = useState('')
  const [cmp, setCmp] = useState<{ version: string; data: CompareView } | null>(null)
  const go = useNavigate()
  const compare = () => { if (cmp?.version !== version) void run(async () => setCmp({ version, data: await call<CompareView>('/help/compare') })) }
  const s = v?.settings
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
            <div className="metrics"><div><b>{cmp.data.counts.eligible}</b>Éligibles</div><div><b>{cmp.data.counts.unknown}</b>À confirmer</div><div><b>{cmp.data.counts.ineligible}</b>Non éligibles</div></div>
            {cmp.data.programmes.map((c) => <ProgramCard key={c.id} card={c} />)}
            <p className="muted">Indications issues d’un vérificateur de règles et d’une base aux sources datées, pas une décision officielle.</p>
          </>
        )}
      </Expander>
      <Expander title="Réglages avancés">
        {s && (
          <>
            <p className="muted">{s.keys ? `Modèle de langage actif (${s.keys > 1 ? `${s.keys} clés, ${s.usable} disponibles` : '1 clé'})` : <>Aucun modèle de langage configuré : tout fonctionne avec les solutions de repli. Les clés se définissent dans <code>.env</code> (<code>GEMINI_API_KEYS</code>).</>}</p>
            <p className="muted">L’IA extrait seulement des valeurs de vos phrases et répond à partir de la base. L’éligibilité est décidée par le moteur de règles, jamais par l’IA.</p>
            <p className="muted">Recherche : <strong>{s.search.length ? `hybride (${s.search.join('/')} embeddings + mots-clés)` : 'mots-clés seulement'}</strong>{!s.search.length && <> - lancez <code>python -m rag.build_index --provider gemini</code></>}{s.stale.length > 0 && ` - index périmé pour ${s.stale.join(', ')} : reconstruisez-le`}</p>
            <p className="muted">Moteur de graphe : {s.graph}</p>
          </>
        )}
        <button disabled={busy} onClick={async () => { if (await run(() => post('/session/reset'))) go('/') }}>Recommencer à zéro</button>
        <p className="muted" style={{ marginTop: '.5rem' }}>Efface toute la session : identité, réponses, pièces et documents construits.</p>
      </Expander>
      {error && <Alert level="error">{error}</Alert>}
    </section>
  )
}
