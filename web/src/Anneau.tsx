import { useEffect, useState } from 'react'
import { useReducedMotion } from './motion'
import { anneau, maille, type Pose } from './visage'

const PAS = 50 // ms

/** De 0 à 1 et retour, sans arrêt ; 1 (la pose atteinte) si la personne demande moins de mouvement. */
function useVaEtVient(arret: boolean) {
  const [k, setK] = useState(1)
  useEffect(() => {
    if (arret) return setK(1)
    let t = 0
    const id = window.setInterval(() => { t += 0.07; setK((1 - Math.cos(t)) / 2) }, PAS)
    return () => clearInterval(id)
  }, [arret])
  return k
}

/** Le guide des poses : 48 traits, une maille de visage qui montre le mouvement demandé, une flèche du côté à suivre. Il ne valide rien. */
export function Anneau({ faites, enCours, dit }: { faites: Pose[]; enCours: Pose | null; dit: string }) {
  const k = useVaEtVient(useReducedMotion() || !enCours)
  return (
    <div className="anneau">
      <svg className="traits" viewBox="-130 -130 260 260" role="img" aria-label={dit}>
        {anneau(faites, enCours).map((etat, i) => <rect key={i} className={etat} x="-2" y="-127" width="4" height="18" rx="2" transform={`rotate(${i * 7.5})`} />)}
      </svg>
      <svg className="maille" viewBox="0 0 120 120" role="img" aria-label={enCours ? `Dessin d’un visage qui montre le mouvement : ${enCours.texte}` : 'Dessin d’un visage de face'}>
        {maille((enCours?.lacet ?? 0) * k, (enCours?.tangage ?? 0) * k).map((t, i) => <t.forme key={i} className={t.classe} {...t.attributs} />)}
      </svg>
      {enCours && enCours.cote !== 'face' && <span className={`fleche ${enCours.cote}`} aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M19 12H5M11 6l-6 6 6 6" /></svg></span>}
    </div>
  )
}
