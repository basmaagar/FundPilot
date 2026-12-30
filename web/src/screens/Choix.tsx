import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import programmes, { type Programme } from 'virtual:programmes'
import { post, useView } from '../api'
import { BESOINS, classer, dureeEnMots, DUREES, estCredit, repond, TYPES, type Mots } from '../choix'
import type { ProgrammeView } from '../types'
import { Alert, KindBadges, KindFilters, Loading, Screen, short } from '../ui'

export const TITRE = (en = false) => /* \u2060 : « voulez-vous » ne se coupe pas */ (en ? 'Where would you like to start?' : 'Par où voulez-\u2060vous commencer ?')

/** Les deux entrées de l'étape Choix, et le texte d'aide de celle qui est ouverte. */
export function Entrees({ ici, en = false }: { ici: 'programme' | 'objectif'; en?: boolean }) {
  const go = useNavigate()
  const bouton = (cle: typeof ici, texte: string) => <button type="button" aria-pressed={ici === cle} onClick={() => { if (ici !== cle) go('/' + cle) }}>{texte}</button>
  return (
    <>
      <div className="entrees" role="group" aria-label={TITRE(en)}>
        {bouton('programme', en ? 'I know my programme' : 'Je connais mon programme')}
        {bouton('objectif', en ? 'I start from my goal' : 'Je pars de mon objectif')}
      </div>
      <p className="muted aide">{ici === 'programme' ? 'Vous savez déjà ce que vous voulez : voici tous les programmes. Choisissez-en un, ou filtrez par type de financement.'
        : en ? 'Tell us what you want to finance: a few questions, one at a time, then we compare the routes. Your need and the length only sort the programmes, they never change your eligibility.'
          : 'Dites ce que vous voulez financer : quelques questions, une à la fois, puis nous comparons les pistes. Le besoin et la durée ne font que trier les programmes, ils ne changent jamais votre admissibilité.'}</p>
    </>
  )
}

export interface Envies { besoin: string; duree: string }

/** Besoin et durée souhaitée : des boutons, un seul actif par ligne. */
export function PanneauEnvies({ envies, onChange, en }: { envies: Envies; onChange: (e: Envies) => void; en: boolean }) {
  const ligne = (cle: keyof Envies, titre: string, choix: Record<string, { mots: Mots }>) => (
    <div className="filters" role="group" aria-label={titre}>
      <h3>{titre}</h3>
      {[['', en ? 'No preference' : 'Peu importe'], ...Object.entries(choix).map(([k, x]) => [k, x.mots[en ? 1 : 0]])].map(([k, mot]) => (
        <button key={k} type="button" aria-pressed={envies[cle] === k} onClick={() => onChange({ ...envies, [cle]: k })}>{mot}</button>
      ))}
    </div>
  )
  const offerts = Object.fromEntries(Object.entries(BESOINS).filter(([k]) => k !== 'pret_honneur' || programmes.some((p) => repond(p, k))))
  return (
    <section className="card envies">
      {ligne('besoin', en ? 'Your need' : 'Votre besoin', offerts)}
      {ligne('duree', en ? 'Credit length you want' : 'Durée de crédit souhaitée', DUREES)}
      <p className="muted">{en ? 'These lengths are FundPilot’s own markers, not official categories. A programme with no published length stays on screen.' : 'Ces durées sont des repères de FundPilot, pas des catégories officielles. Un programme sans durée publiée reste affiché.'}</p>
    </section>
  )
}

/** Tous les programmes de la base. Sans `envies`, dans leur ordre d'origine ; avec, classés par besoin puis par durée. */
export function Catalogue({ envies, choisi, busy, onPick, en = false }: { envies?: Envies; choisi?: string; busy: boolean; onPick: (id: string) => void; en?: boolean }) {
  const [type, setType] = useState('')
  const mots = (t: string) => ({ value: t, label: TYPES[t][en ? 1 : 0] })
  const types = Object.keys(TYPES).map((t) => ({ ...mots(t), count: programmes.filter((p) => p.types.includes(t)).length })).filter((t) => t.count)
  const liste = (envies ? classer(programmes, envies.besoin, envies.duree) : programmes).filter((p) => !type || p.types.includes(type))
  const tri = envies && (envies.besoin || envies.duree)
  const carte = (p: Programme) => {
    const on = p.id === choisi, nom = en ? p.name_en : p.name, duree = dureeEnMots(p.duree, en)
    return (
      <li key={p.id} className={on ? 'on' : ''}>
        <p><KindBadges types={p.types.map(mots)} en={en} />{envies && repond(p, envies.besoin) && <span className="badge voulu">{en ? 'Matches your need' : 'Correspond à votre besoin'}</span>}</p>
        <h3>{nom}</h3>
        <dl>
          <div><dt>{p.types.includes('garantie') ? (en ? 'Guarantee ceiling' : 'Plafond de la garantie') : en ? 'Ceiling' : 'Plafond'}</dt><dd>{p.plafond === null ? (en ? 'not stated' : 'non précisé') : `${p.plafond.toLocaleString(en ? 'en-US' : 'fr-FR')}\u00a0MDH`}</dd></div>
          {estCredit(p) && <div><dt>{en ? 'Credit length' : 'Durée du crédit'}</dt><dd>{duree ?? (en ? 'not stated' : 'non précisée')}</dd></div>}
        </dl>
        <p className="cite">Source : <a href={p.source.url} target="_blank" rel="noreferrer">{en ? p.source.title_en : p.source.title}</a>, {en ? p.source.date_en : p.source.date}</p>
        <button type="button" aria-pressed={choisi === undefined ? undefined : on} disabled={busy} onClick={() => onPick(p.id)}>{on ? 'Programme choisi' : en ? 'Choose this programme' : 'Choisir ce programme'}<span className="sr"> : {nom}</span></button>
      </li>
    )
  }
  return (
    <>
      <h2>{envies ? (en ? 'The routes that fit you' : 'Les pistes qui vous correspondent') : 'Tous les programmes'}</h2>
      <p className="muted" role="status">{liste.length} programme{liste.length > 1 ? 's' : ''}{tri && (en ? ', sorted by your need and your length' : ', classés selon votre besoin et votre durée')}</p>
      <KindFilters types={types} value={type} onChange={setType} en={en} />
      <ul className="routes catalogue">{liste.map(carte)}</ul>
    </>
  )
}

/** « Je connais mon programme » : le choix seulement. Ses questions et son verdict sont à l'étape Piste. */
export default function Choix() {
  const { view: v, error, busy, act, reload } = useView<ProgrammeView>('/programme')
  const go = useNavigate()
  if (!v) return <Loading error={error} retry={reload} />
  return (
    <Screen step={0} eyebrow="Étape 1 · Votre programme" title={TITRE()} lede="Deux entrées possibles. Dans les deux cas, la suite est la même : quelques questions, puis les verdicts.">
      <Entrees ici="programme" />
      {error && <Alert level="error">{error}</Alert>}
      <Catalogue choisi={v.pick} busy={busy} onPick={(id) => void act(() => post('/programme', { pick: id }))} />
      <section className="nuit retenu" aria-label="Programme choisi">
        <p role="status">Programme choisi : <b>{short(v.programmes.find((p) => p.id === v.pick)?.name ?? '')}</b></p>
        <button className="primary" disabled={busy} onClick={() => go('/programme/piste')}>Continuer vers la piste</button>
      </section>
    </Screen>
  )
}
