import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, post, useView } from '../api'
import type { Application, TrackerView } from '../types'
import { Alert, Expander, Loading, Select, Text } from '../ui'

type Act = (fn: () => Promise<TrackerView>) => Promise<boolean>
const fr = (iso: string | null) => (iso ? iso.split('-').reverse().join('/') : '')
const today = () => new Date().toLocaleDateString('sv') // AAAA-MM-JJ, heure locale

// les six statuts de services/tracker.py, dans l'ordre
const LINE = [['draft', 'Brouillon'], ['dossier_ready', 'Dossier prêt'], ['sent', 'Envoyé'], ['receipt_received', 'Récépissé reçu'], ['waiting', 'En attente de réponse'], ['answered', 'Réponse reçue']]

/** La ligne de progression : le statut en cours y porte le badge, il n'est donc écrit qu'une fois. */
function Line({ a }: { a: Application }) {
  const at = LINE.findIndex(([k]) => k === a.status)
  return (
    <ol className="line" aria-label="Progression de la demande">
      {LINE.map(([k, label], i) => (
        <li key={k} className={i < at ? 'done' : i === at ? 'now' : ''} aria-current={i === at ? 'step' : undefined}>
          <i aria-hidden="true">{i < at ? '✓' : i + 1}</i>
          {i === at ? <span className={`badge ${a.outcome === 'accepted' ? 'eligible' : a.outcome === 'refused' ? 'ineligible' : ''}`}>{a.status_label}{a.outcome_label && ` : ${a.outcome_label.toLowerCase()}`}</span>
            : <span className="word">{label}{i < at && <span className="sr"> (fait)</span>}</span>}
        </li>
      ))}
    </ol>
  )
}

export default function Tracker() {
  const { view: v, error, busy, act, reload } = useView<TrackerView>('/tracker')
  const go = useNavigate()
  useEffect(() => { document.title = 'Suivi - FundPilot' }, [])
  if (!v) return <Loading error={error} retry={reload} />
  return (
    <main id="contenu">
      <p className="eyebrow">Après le dépôt</p>
      <h1>Suivi de vos demandes</h1>
      <p className="lede">Où en est chaque demande, et ce qu’il reste à faire. Le statut avance tout seul quand vous construisez ou envoyez un dossier.</p>
      {error && <Alert level="error">{error}</Alert>}
      {!v.applications.length && <Alert>Aucune demande pour l’instant. Elle apparaît ici dès que vous retenez un programme à l’étape Dossier. <div className="row"><button onClick={() => go('/dossier')}>Aller au dossier</button></div></Alert>}
      {v.applications.map((a) => <Item key={[a.programme_id, a.sent_date, a.receipt_number].join()} a={a} v={v} act={act} busy={busy} />)}
      <p className="muted">Ce suivi est gardé dans un fichier de cet ordinateur, sans nom, numéro de CIN, coordonnées ni pièces. Il reste après la fermeture de la page.</p>
      {v.applications.length > 0 && (
        <div className="row">
          <a className="button" href="/api/tracker/export" download="fundpilot-suivi.json">Exporter (JSON)</a>
          <button disabled={busy} onClick={() => { if (confirm('Effacer tout le suivi ? Cette action est définitive.')) void act(() => call('/tracker', { method: 'DELETE' })) }}>Tout supprimer</button>
        </div>
      )}
    </main>
  )
}

function Item({ a, v, act, busy }: { a: Application; v: TrackerView; act: Act; busy: boolean }) {
  const [day, setDay] = useState(a.sent_date ?? today())
  const [number, setNumber] = useState(a.receipt_number ?? '')
  const [note, setNote] = useState(a.note)
  const base = `/tracker/${a.programme_id}`
  const again = a.status === 'answered' && a.outcome !== 'accepted'
  return (
    <section className="card" aria-label={a.name}>
      <h3>{a.name}</h3>
      <Line a={a} />
      {a.overdue && <p><span className="badge ineligible"><span aria-hidden="true">!</span> <span>Attente trop longue</span></span></p>}
      <p><strong>Prochaine action :</strong> {a.next_action}</p>
      <p className="muted">
        Créée le {fr(a.created)}{a.sent_date && ` · Envoyée le ${fr(a.sent_date)}`}{a.receipt_number && ` · Récépissé ${a.receipt_number}`}
        {a.expected_response_date ? ` · Réponse attendue le ${fr(a.expected_response_date)}` : a.sent_date && !a.has_delay ? ' · Aucun délai de réponse publié' : ''} · Mise à jour le {fr(a.updated)}
      </p>
      {a.overdue && <Expander title="Message de relance à copier"><pre tabIndex={0}>{a.follow_up}</pre><button onClick={() => void navigator.clipboard.writeText(a.follow_up)}>Copier le message</button></Expander>}
      {(!a.sent_date || again) && (
        <form className="row" onSubmit={(e) => { e.preventDefault(); void act(() => post(base + '/sent', { date: day })) }}>
          <Text label="Date d’envoi" type="date" value={day} onChange={setDay} />
          <button className="primary" disabled={busy}>Marquer comme envoyé</button>
        </form>
      )}
      {a.sent_date && <Select label="Réponse de l’organisme" value={a.outcome ?? ''} empty="Pas encore de réponse" options={v.outcomes} onChange={(outcome) => void act(() => post(base + '/answer', { outcome }))} />}
      <Expander title="Modifier">
        {a.sent_date && !again && a.status !== 'answered' && (
          <form onSubmit={(e) => { e.preventDefault(); void act(() => post(base + '/sent', { date: day })) }}>
            <Text label="Date d’envoi" type="date" value={day} onChange={setDay} />
            <button disabled={busy}>Corriger la date</button>
          </form>
        )}
        {a.sent_date && (
          <form onSubmit={(e) => { e.preventDefault(); void act(() => post(base + '/receipt', { number })) }}>
            <Text label="Numéro de récépissé" value={number} onChange={setNumber} />
            <button disabled={busy || !number.trim()}>Enregistrer le récépissé</button>
          </form>
        )}
        <form onSubmit={(e) => { e.preventDefault(); void act(() => post(base + '/note', { note })) }}>
          <Text label="Note" rows={3} value={note} onChange={setNote} warn={note.length > v.note_max ? `${note.length} caractères sur ${v.note_max}` : undefined}
            help={`${v.note_max} caractères au plus. N’écrivez ni nom, ni numéro de CIN, ni coordonnées.`} />
          <button disabled={busy || note.length > v.note_max}>Enregistrer la note</button>
        </form>
        <p><button className="link" disabled={busy} onClick={() => { if (confirm(`Supprimer ${a.name} du suivi ?`)) void act(() => call(base, { method: 'DELETE' })) }}>Supprimer cette demande du suivi</button></p>
      </Expander>
    </section>
  )
}
