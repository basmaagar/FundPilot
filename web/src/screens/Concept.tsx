import { useEffect, useRef, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import programmes from 'virtual:programmes'
import { markVisited } from '../intro'
import { Finder, Verdict } from '../ui'

const ASKED = ['Quel programme ?', 'Quels documents ?', 'Suis-je admissible ?', 'Combien puis-je obtenir ?', 'Quel guichet ?', 'Et après le dépôt ?']
const PROMISES = ['Des règles sourcées', 'Une CIN lue sur votre ordinateur', 'Des montants calculés par le code', 'Rien ne part sans votre accord']
const delays = programmes.filter((p) => p.delay)

/** « Le concept » : ce que fait FundPilot, en cinq chapitres. Une page d'explication, hors des cinq étapes : elle n'appelle pas l'API. */
export default function Concept() {
  const go = useNavigate()
  const { hash } = useLocation()
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => { document.title = 'Le concept - FundPilot' }, [])
  useEffect(() => {
    const chapter = hash && document.getElementById(hash.slice(1))
    if (chapter) { chapter.scrollIntoView(); chapter.focus({ preventScroll: true }) } else { window.scrollTo(0, 0); title.current?.focus({ preventScroll: true }) }
  }, [hash])
  return (
    <main id="contenu" className="concept">
      <section className="full nuit opening">
        <div className="wide">
          <div>
            <h1 ref={title} tabIndex={-1}>Vous avez un projet. Personne ne vous a dit par où commencer.</h1>
            <p className="lede">Vous avez l’idée, un peu d’épargne, et devant vous des programmes, des guichets, des pièces à fournir. Voici comment FundPilot change votre parcours.</p>
          </div>
          <ul className="bubbles" aria-hidden="true">{ASKED.map((q) => <li key={q}>{q}</li>)}</ul>
        </div>
      </section>

      <Chapter id="piste" n="01" title="La piste" lead="Des questions simples, une réponse argumentée." visual={
        <ul className="mini">
          <li className="tone eligible"><Verdict value="eligible" /><b>Programme A</b><small>Source citée, datée</small></li>
          <li className="tone unknown"><Verdict value="unknown" /><b>Programme B</b><small>Un point reste à confirmer</small></li>
          <li className="tone ineligible"><Verdict value="ineligible" /><b>Programme C</b><small>La règle non remplie est indiquée</small></li>
        </ul>}>
        <p>Vous dites ce que vous voulez financer. FundPilot confronte vos réponses aux règles de {programmes.length} programmes et vous montre ceux qui vous correspondent.</p>
        <p>Chaque statut est rendu par des règles écrites dans le code, avec la raison et la source. Si une information manque, il le dit au lieu de deviner.</p>
      </Chapter>

      <Chapter id="preuve" n="02" title="La preuve" lead="Votre identité, vérifiée sur votre ordinateur." visual={<Finder found />}>
        <p>Votre carte est lue et votre visage est comparé à sa photo, sur l’ordinateur où FundPilot est installé. C’est ce qui permet de remplir le dossier à votre nom, sans erreur de recopie, et de rendre plus difficile un dépôt fait par quelqu’un d’autre.</p>
        <p>Vous relisez et corrigez chaque champ. Les images sont effacées après usage. Une aide en ligne à la lecture existe : elle est désactivée par défaut et demande votre consentement.</p>
      </Chapter>

      <Chapter id="dossier" n="03" title="Le dossier" lead="Des documents prêts à relire, en français." visual={
        <div className="fan"><i>CV</i><i>Business plan</i><i>Prévisions</i><span className="badge eligible">✓ Calculé par le code</span></div>}>
        <p>Vos réponses deviennent des documents Word : business plan, prévisions, plan de financement, CV. Vous répondez une fois, elles servent partout.</p>
        <p>L’IA aide à rédiger les textes. Les montants, eux, sont calculés par le code. Ce qui manque est signalé, jamais inventé.</p>
      </Chapter>

      <Chapter id="depot" n="04" title="Le dépôt" lead="L’agent remplit, vous approuvez." visual={
        <div className="deposit">
          <ol className="log">{['Formulaire ouvert', 'Champs remplis', 'Pièces jointes', 'Votre accord reçu'].map((x) => <li key={x}><span className="tick" aria-hidden="true">✓</span> {x}</li>)}</ol>
          <span className="stamp">Déposé</span>
        </div>}>
        <p>Le dépôt est automatisé : un agent remplit le formulaire du portail de démonstration et joint vos documents. Chaque geste est noté dans un journal que vous pouvez lire.</p>
        <p>Avant l’envoi, il s’arrête et vous montre le résumé. Rien ne part sans votre accord. Le récépissé est ensuite comparé à vos données.</p>
      </Chapter>

      <Chapter id="attente" n="05" title="L’attente" real lead="Vous savez où en est votre demande." visual={
        delays.length ? <div className="delays">{delays.map((p) => <p key={p.id}><b>{p.delay!.days}</b> jours<small>{p.name_en} : délai de réponse publié</small></p>)}</div>
          : <div className="delays"><p>Prochaine action<small>Toujours affichée dans le suivi</small></p></div>}>
        <p>Le suivi garde la date d’envoi, le numéro de récépissé et la prochaine action à faire.</p>
        {delays.length > 0 && <p>Quand un délai de réponse est publié, FundPilot vous prévient s’il est dépassé et prépare le message de relance. Aujourd’hui, c’est le cas pour {delays.map((p) => `${p.name_en} (${p.delay!.days} jours)`).join(', ')}. Pour les autres programmes, aucun délai n’est annoncé.</p>}
        {delays.map((p) => p.delay!.source && <p key={p.id} className="cite">Source : <a href={p.delay!.source.url} target="_blank" rel="noreferrer">{p.delay!.source.title}</a>, {p.delay!.source.date}</p>)}
      </Chapter>

      <section className="full nuit creed">
        <h2>L’IA rédige. Le code décide. Vous gardez la main.</h2>
        <ul>{PROMISES.map((x) => <li key={x}><span aria-hidden="true">✓</span> {x}</li>)}</ul>
      </section>
      <section className="full call">
        <h2>De l’idée au récépissé, sans se perdre.</h2>
        <button className="primary" onClick={() => { markVisited(); go('/objectif') }}>Commencer</button>
      </section>
      <p className="muted fiction">Les exemples sont fictifs. Identités synthétiques uniquement sur la version hébergée.</p>
    </main>
  )
}

function Chapter({ id, n, title, lead, visual, real, children }: { real?: boolean; id: string; n: string; title: string; lead: string; visual: ReactNode; children: ReactNode }) {
  return (
    <section className="chapter" id={id} tabIndex={-1} aria-labelledby={`t-${id}`}>
      <div className="arch scene">{visual}{!real && <small className="fictional">Exemple fictif</small>}</div>
      <div className="words">
        <span className="number" aria-hidden="true">{n}</span>
        <h2 id={`t-${id}`}>{title}</h2>
        <p className="lead">{lead}</p>
        {children}
      </div>
    </section>
  )
}
