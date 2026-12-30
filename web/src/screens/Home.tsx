import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import programmes from 'virtual:programmes'
import { useView } from '../api'
import { useReducedMotion } from '../motion'
import type { GoalView, Session, TrackerView } from '../types'
import { Alert } from '../ui'

const HOW = [
  ['Choix', 'Votre programme, ou la piste que FundPilot recommande.'],
  ['Piste', 'Votre éligibilité, avec les raisons et les sources.'],
  ['Identité', 'CIN et visage, sur cet ordinateur. Nécessaire pour créer le dossier.'],
  ['Dossier', 'Les documents Word en français, prêts à relire.'],
  ['Envoi', 'Dépôt automatisé sur le portail et suivi, avec votre accord.'],
]
// Dessins d'exemple : aucune vraie carte, aucun vrai dossier.
const PAPERS = [
  { name: 'Carte d’identité', note: 'Sara, personnage fictif', tone: 'lavande' },
  { name: 'Business plan', note: 'Atelier de Sara', tone: 'papier' },
  { name: 'Plan de financement', note: 'Besoins et ressources', tone: 'sable' },
  { name: 'CV du porteur', note: 'Sara, personnage fictif', tone: 'papier' },
  { name: 'Récépissé', note: 'Portail de démonstration', tone: 'menthe' },
]
const EVERY = 3800, FALL = 600 // ms

/** La carte du dessus tombe, puis repasse derrière les autres. */
function CardSwap({ still }: { still: boolean }) {
  const [top, setTop] = useState(0)
  const [falling, setFalling] = useState(false)
  useEffect(() => {
    if (still) return
    let back = 0
    const t = window.setInterval(() => {
      setFalling(true)
      back = window.setTimeout(() => { setFalling(false); setTop((n) => (n + 1) % PAPERS.length) }, FALL)
    }, EVERY)
    return () => { clearInterval(t); clearTimeout(back); setFalling(false) }
  }, [still])
  return (
    <div className="swap" role="img" aria-label="Exemples fictifs de documents : carte d’identité spécimen, business plan, plan de financement, CV, récépissé">
      {PAPERS.map((p, i) => {
        const at = (i - top + PAPERS.length) % PAPERS.length
        return (
          <div key={p.name} data-at={at} className={`paper ${p.tone}${at === 0 && falling ? ' fall' : ''}`} style={{ '--at': at, zIndex: PAPERS.length - at } as React.CSSProperties}>
            <span className="specimen">SPÉCIMEN · exemple fictif</span>
            <b>{p.name}</b><small>{p.note}</small>
            <i /><i /><i /><i />
          </div>
        )
      })}
    </div>
  )
}

export default function Home() {
  const { view, error, reload } = useView<Session>('/session')
  const goal = useView<GoalView>('/goal').view
  const sent = useView<TrackerView>('/tracker').view?.applications.length ?? 0
  const go = useNavigate()
  const reduced = useReducedMotion()
  const [paused, setPaused] = useState(false) // le curseur est sur la bande des programmes
  useEffect(() => { document.title = 'FundPilot - financement des entreprises au Maroc' }, [])
  // où reprendre : le dossier commencé, sinon les questions en cours, sinon les demandes suivies
  const resume = view?.route ? { to: view.verified ? '/dossier' : '/identite', title: `Dossier en cours : ${view.route}`,
      next: view.verified ? 'Votre identité est vérifiée : vous pouvez préparer le dossier.' : 'Prochaine étape : vérifier votre identité pour créer le dossier.' }
    : view && goal?.goal_label ? { to: '/objectif', title: `Votre objectif : ${goal.goal_label}`, next: goal.stage === 'result' ? 'Les pistes comparées vous attendent.' : 'Vos réponses sont gardées : continuez les questions.' }
    : view && sent ? { to: '/suivi', title: `${sent} demande${sent > 1 ? 's' : ''} dans votre suivi`, next: 'Retrouvez le récépissé et la prochaine action.' } : null
  const names = (hidden: boolean) => <ul aria-hidden={hidden || undefined}>{programmes.map((p) => <li key={p.id}>{p.name}</li>)}</ul>
  return (
    <main id="contenu" className="home">
      <div className="hero">
        <div>
          <p className="eyebrow">Financement des entreprises au Maroc</p>
          <h1>De la CIN au <em>récépissé</em>, en un seul parcours.</h1>
          <p className="lede">FundPilot trouve le financement qui vous correspond, vérifie votre éligibilité avec des règles sourcées, rédige votre dossier en français et s’occupe du dépôt automatisé, avec votre accord.</p>
        </div>
        <div className="arch stage"><CardSwap still={reduced || paused} /></div>
      </div>
      {error && <Alert level="error">{error} <button className="link" onClick={reload}>Réessayer</button></Alert>}
      {resume && (
        <section className="card resume" aria-label="Dossier en cours">
          <div>
            <p><strong>{resume.title}</strong></p>
            <p className="muted">{resume.next}</p>
          </div>
          <button className="primary" onClick={() => go(resume.to)}>Reprendre où j’en étais</button>
        </section>
      )}
      <div className="grid2">
        <section className="card door">
          <h2>Je connais mon programme</h2>
          <p>Choisissez-le dans la liste : quelques questions suffisent pour savoir si vous y avez droit.</p>
          <button className="primary" onClick={() => go('/programme')}>Choisir un programme</button>
        </section>
        <section className="card door lavande">
          <h2>Je pars de mon objectif</h2>
          <p>Dites ce que vous voulez financer. FundPilot compare les pistes selon le montant, le coût et les délais, et recommande la meilleure.</p>
          <button className="primary" onClick={() => go('/objectif')}>Trouver la meilleure piste</button>
        </section>
      </div>
      <section className="band nuit" aria-labelledby="programmes" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
        <h2 id="programmes">Les {programmes.length} programmes que FundPilot connaît</h2>
        <div className={`marquee${paused ? ' paused' : ''}`}>{names(false)}{!reduced && names(true)}</div>
      </section>
      <h2>Comment cela se passe</h2>
      <ol className="how">{HOW.map(([t, d], i) => <li key={t}><i aria-hidden="true">{i + 1}</i><b>{t}</b>{d}</li>)}</ol>
      <p className="muted">Vos photos d’identité sont effacées après usage et ne sont jamais envoyées à un modèle. Les indications d’éligibilité ne sont pas une décision officielle.</p>
    </main>
  )
}
