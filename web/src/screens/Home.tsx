import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useView } from '../api'
import type { Session } from '../types'
import { Alert } from '../ui'

const HOW = [
  ['Choix', 'Votre programme, ou la piste que FundPilot recommande.'],
  ['Piste', 'Votre éligibilité, avec les raisons et les sources.'],
  ['Identité', 'CIN et visage, sur cet ordinateur. Nécessaire pour créer le dossier.'],
  ['Dossier', 'Les documents Word en français, prêts à relire.'],
  ['Envoi', 'Dépôt sur le portail et suivi, avec votre accord.'],
]

export default function Home() {
  const { view, error, reload } = useView<Session>('/session')
  const go = useNavigate()
  useEffect(() => { document.title = 'FundPilot - financement des entreprises au Maroc' }, [])
  return (
    <main id="contenu">
      <div className="hero">
        <p className="eyebrow">Financement des entreprises au Maroc</p>
        <h1>Du bon programme au <em>dossier déposé</em>.</h1>
        <p className="lede">FundPilot trouve le financement qui vous correspond, vérifie votre éligibilité avec des règles sourcées, rédige votre dossier en français et le dépose pour vous.</p>
      </div>
      {error && <Alert level="error">{error} <button className="link" onClick={reload}>Réessayer</button></Alert>}
      {view?.route && (
        <section className="card" aria-label="Dossier en cours">
          <p><strong>Dossier en cours : {view.route}</strong></p>
          <p className="muted">{view.verified ? 'Votre identité est vérifiée : vous pouvez préparer le dossier.' : 'Prochaine étape : vérifier votre identité pour créer le dossier.'}</p>
          <button className="primary" onClick={() => go(view.verified ? '/dossier' : '/identite')}>{view.verified ? 'Reprendre' : 'Vérifier mon identité'}</button>
        </section>
      )}
      <div className="grid2">
        <section className="card gold door">
          <p className="eyebrow">Programme connu</p>
          <h3>Je connais mon programme</h3>
          <p>Intelaka, Damane Express, Tamwil Moumtaz… Choisissez-le : quelques questions suffisent pour savoir si vous y avez droit.</p>
          <button className="primary" onClick={() => go('/programme')}>Choisir un programme</button>
        </section>
        <section className="card gold door">
          <p className="eyebrow">Votre besoin</p>
          <h3>Je pars de mon objectif</h3>
          <p>Dites ce que vous voulez financer. FundPilot compare les pistes selon le montant, le coût et les délais, et recommande la meilleure.</p>
          <button className="primary" onClick={() => go('/objectif')}>Trouver la meilleure piste</button>
        </section>
      </div>
      <p className="eyebrow" style={{ marginTop: '2rem' }}>Comment cela se passe</p>
      <ol className="how">{HOW.map(([t, d], i) => <li key={t}><i aria-hidden="true">{['I', 'II', 'III', 'IV', 'V'][i]}</i><b>{t}</b>{d}</li>)}</ol>
      <p className="muted">Vos pièces d’identité restent sur cet ordinateur et sont effacées après usage. Les indications d’éligibilité ne sont pas une décision officielle.</p>
    </main>
  )
}
