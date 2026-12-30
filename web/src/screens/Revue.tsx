import { useCallback, useEffect, useRef, useState } from 'react'
import { call, post } from '../api'
import { useReducedMotion } from '../motion'
import type { Desk, RevueMessage, RevueRemarque, RevueVue } from '../types'
import { Alert, nb, Text } from '../ui'

const RELEVE = 700 // comme le reste de l'application
const PAS = 700 // sans modèle, tout est prêt d'un coup : les messages se lisent quand même l'un après l'autre
const GRAVITE: Record<RevueRemarque['severite'], string> = { bloquant: 'Bloquant', a_revoir: 'À revoir', conseil: 'Conseil' }
const INITIALE: Record<RevueMessage['role'], string> = { redacteur: 'R', banquier: 'B', verificateur: 'V', systeme: 'i', resultat: '✓' }

/** « Revue du dossier » : l'échange des trois agents en direct, puis la décision. Rien n'est remplacé sans clic. */
export default function Revue({ d, onChange }: { d: Desk; onChange: () => void }) {
  const reduit = useReducedMotion()
  const [id, setId] = useState(d.revue.id)
  const [vue, setVue] = useState<RevueVue | null>(null)
  const [fil, setFil] = useState<RevueMessage[]>([])
  const [montres, setMontres] = useState(0)
  const [erreur, setErreur] = useState('')
  const [occupe, setOccupe] = useState(false)
  const [edite, setEdite] = useState(false)
  const [mode, setMode] = useState(d.revue.defaut)
  const recus = useRef(0)
  const reprise = useRef(!!d.revue.id) // une revue retrouvée au chargement ne se rejoue pas
  const courant = useRef(id)

  const recevoir = useCallback((v: RevueVue) => {
    if (v.id !== courant.current) return
    setVue(v)
    const neufs = v.evenements.filter((m) => m.n > recus.current)
    if (neufs.length) { recus.current = neufs[neufs.length - 1].n; setFil((old) => [...old, ...neufs]) }
    if (reprise.current) { setMontres(recus.current); reprise.current = false }
  }, [])
  const lire = useCallback(async () => {
    try { recevoir(await call<RevueVue>(`/revue/${courant.current}/evenements?apres=${recus.current}`)); setErreur('') } catch (e) { setErreur((e as Error).message) }
  }, [recevoir])

  useEffect(() => { if (id) void lire() }, [id, lire])
  const enCours = vue?.etat === 'en_cours'
  useEffect(() => {
    if (!enCours) return
    let fini = false, t = 0
    const tour = () => { t = window.setTimeout(async () => { await lire(); if (!fini) tour() }, RELEVE) }
    tour()
    return () => { fini = true; clearTimeout(t) }
  }, [enCours, lire])
  useEffect(() => {
    if (montres >= fil.length) return
    if (reduit) { setMontres(fil.length); return }
    const t = window.setTimeout(() => setMontres((n) => n + 1), montres ? PAS : 0)
    return () => clearTimeout(t)
  }, [montres, fil.length, reduit])

  const geste = async (fn: () => Promise<void>) => { setOccupe(true); setErreur(''); try { await fn() } catch (e) { setErreur((e as Error).message) } finally { setOccupe(false) } }
  const demarrer = () => geste(async () => {
    const v = await post<RevueVue>('/revue/demarrer', { programme: d.id, mode })
    courant.current = v.id; recus.current = 0; reprise.current = false
    setFil([]); setMontres(0); setEdite(false); setId(v.id); recevoir(v)
  })
  const arreter = () => geste(async () => { recevoir(await post<RevueVue>(`/revue/${id}/arreter?apres=${recus.current}`)) })
  const decider = (choix: string, textes?: Record<string, string>) => geste(async () => {
    recevoir(await post<RevueVue>(`/revue/${id}/accepter?apres=${recus.current}`, { choix, textes }))
    setEdite(false)
    if (choix !== 'garder') onChange()
  })

  const lus = fil.slice(0, montres)
  const arretee = vue?.etat === 'arretee'
  const active = !!vue && !arretee && vue.etat !== 'erreur' && (enCours || montres < fil.length) // l'échange se déroule encore à l'écran
  const finie = vue?.etat === 'terminee' && !active
  const modele = vue && (active || finie) ? vue.mode === 'modele' : mode === 'modele'
  const suivant = mode === 'modele'
  const banquier = modele ? 'Banquier' : 'Banquier automatique'
  const tour = lus.length ? lus[lus.length - 1].tour : 0
  return (
    <section className="revue" aria-labelledby={`revue-${d.id}`}>
      <div className="revue-tete">
        <div>
          <p className="eyebrow">Revue du dossier</p>
          <h3 id={`revue-${d.id}`}>Trois agents relisent vos documents.</h3>
        </div>
        <span className={`badge ${modele ? '' : 'type'}`}>{modele ? 'Mode modèle' : 'Mode sans modèle'}</span>
        {active ? <button className="stop" onClick={arreter}>Arrêter</button>
          : <button className={vue ? '' : 'primary'} disabled={occupe} onClick={demarrer}>{vue ? 'Relancer la revue' : 'Faire relire par le banquier'}</button>}
      </div>
      <p className="muted">Le rédacteur écrit, le banquier critique d’après la fiche du programme, le vérificateur contrôle chaque nombre par le code. Vous voyez l’échange en direct et vous gardez le dernier mot.</p>
      {erreur && <Alert level="error">{erreur}</Alert>}
      <div className="revue-corps">
        <div className="fil">
          {!lus.length && !arretee && <p className="fil-vide">L’échange apparaîtra ici, message par message, avec les outils appelés par chaque agent. {d.revue.documents} document(s) seront relus.</p>}
          <ol aria-label="Échange des agents" aria-live="polite" hidden={!lus.length}>{lus.map((m) => <Message key={m.n} m={m} />)}</ol>
          {active && <p className="muted fil-attente" role="status">Les agents travaillent…</p>}
          {arretee && <Alert level="error"><strong>Revue arrêtée.</strong> Vos documents d’origine sont conservés, rien n’a été modifié.</Alert>}
          {vue?.etat === 'erreur' && <Alert level="error">La revue s’est interrompue. Vos documents d’origine sont conservés ; vous pouvez la relancer.</Alert>}
          {finie && vue.resultat && <Decision v={vue} edite={edite} setEdite={setEdite} occupe={occupe} decider={decider} />}
        </div>
        <aside aria-label="Repères de la revue">
          <div className="repere">
            <h4>Les trois rôles</h4>
            <p><i className="point redacteur" aria-hidden="true" /><strong>Rédacteur</strong><br />écrit et révise, sans inventer ni nombre ni nom.</p>
            <p><i className="point banquier" aria-hidden="true" /><strong>{banquier}</strong><br />{modele ? 'critique d’après la fiche, avec la source.' : 'applique la liste de contrôle de la fiche.'} Ne change jamais un verdict.</p>
            <p><i className="point verificateur" aria-hidden="true" /><strong>Vérificateur</strong><br />outils en code : compare chaque nombre, nom et date.</p>
          </div>
          <div className="repere">
            <h4>Compteurs</h4>
            <p>Tour : <strong>{tour}</strong> sur {vue?.tours_max ?? 3} au plus<br />Appels au modèle : <strong>{vue?.appels ?? 0}</strong><br />Plafonds : {vue?.plafond_appel_s ?? 15} s par appel, {vue?.plafond_total_s ?? 60} s au total</p>
          </div>
          <button disabled={active || !d.revue.modele} onClick={() => setMode(suivant ? 'automatique' : 'modele')}>{suivant ? 'Démonstration : passer sans modèle' : 'Revenir au mode modèle'}</button>
          {finie && d.revue.modele && <p className="muted">Prochaine revue : {suivant ? 'avec' : 'sans'} modèle.</p>}
          {!d.revue.modele && <p className="muted">Sans clé Gemini, la revue se fait sans modèle.</p>}
          <p className="muted">Le modèle ne reçoit jamais votre identité, votre numéro de carte ni vos coordonnées.{modele && ' Les textes de votre projet, eux, sont envoyés à Google Gemini.'}</p>
        </aside>
      </div>
    </section>
  )
}

function Message({ m }: { m: RevueMessage }) {
  return (
    <li className={`message ${m.role}`}>
      <span className="avatar" aria-hidden="true">{INITIALE[m.role]}</span>
      <div className="bulle">
        <p className="qui"><strong>{m.nom}</strong> <span>{m.role === 'resultat' ? 'À vous de valider' : m.tour ? `Tour ${m.tour}${m.etiquette && ` · ${m.etiquette}`}` : ''}</span></p>
        <p>{nb(m.texte)}</p>
        {m.outils.length > 0 && <ul className="outils" aria-label="Outils appelés">{m.outils.map((o) => <li key={o}>{o}</li>)}</ul>}
        {m.remarques.length > 0 && <Remarques items={m.remarques} />}
        {m.diffs.map((x) => (
          <div key={x.section} className="diff">
            <h4>{x.titre}</h4>
            <div><strong>Avant</strong><p>{x.avant ? x.morceaux.map((p, i) => (p.op === '=' ? nb(p.t) : p.op === '-' ? <del key={i}>{nb(p.t)}</del> : null)) : <em>Aucun texte dans ce document.</em>}</p></div>
            <div><strong>Après</strong><p>{!x.avant ? nb(x.apres) : x.morceaux.map((p, i) => (p.op === '=' ? nb(p.t) : p.op === '+' ? <ins key={i}>{nb(p.t)}</ins> : null))}</p></div>
          </div>
        ))}
        {m.controles.length > 0 && <ul className="lignes">{m.controles.map((c) => <li key={c.texte}><span className={`gravite ${c.ok ? 'ok' : 'bloquant'}`}>{c.ok ? 'OK' : 'Écart'}</span><span>{nb(c.texte)}</span></li>)}</ul>}
        {m.scores.length > 0 && <dl className="notes">{m.scores.map((s) => <div key={s.document}><dt>{s.nom}</dt><dd aria-label={`${s.avant} sur 10 avant, ${s.apres} sur 10 après`}>{s.avant}/10 → {s.apres}/10</dd></div>)}</dl>}
      </div>
    </li>
  )
}

const EN_VUE = 6 // les plus graves d'abord ; les autres se déplient

function Remarques({ items }: { items: RevueRemarque[] }) {
  if (items.length <= EN_VUE + 1) return <Liste items={items} />
  return <><Liste items={items.slice(0, EN_VUE)} /><details><summary>Voir les {items.length - EN_VUE} autres remarques</summary><Liste items={items.slice(EN_VUE)} /></details></>
}

function Liste({ items }: { items: RevueRemarque[] }) {
  return (
    <ul className="lignes">
      {items.map((r, i) => (
        <li key={i}><span className={`gravite ${r.severite}`}>{GRAVITE[r.severite]}</span>
          <span>{nb(r.texte)} <small>{r.source ? <>Source : <a href={r.source.url} target="_blank" rel="noreferrer">{r.source.titre}</a> ({r.source.date}), {r.source.fiche}</> : 'Avis non sourcé'}</small></span></li>
      ))}
    </ul>
  )
}

function Decision({ v, edite, setEdite, occupe, decider }: { v: RevueVue; edite: boolean; setEdite: (x: boolean) => void; occupe: boolean; decider: (choix: string, textes?: Record<string, string>) => void }) {
  const [textes, setTextes] = useState<Record<string, string>>({})
  const r = v.resultat!
  const sections = r.documents.flatMap((x) => x.sections.map((s) => ({ ...s, doc: x.nom })))
  if (v.decision) {
    return (
      <div className="decision">
        <Alert level="success">{v.decision === 'gardee' ? 'Vos versions sont gardées. Rien n’a changé.' : 'Les documents ont été refaits avec ces versions. Les téléchargements ci-dessus sont à jour. Si vous reconstruisez le dossier, ils repartiront de vos réponses.'}</Alert>
        {v.avertissements.map((x) => <Alert key={x} level="warning">{nb(x)}</Alert>)}
        {v.reutilisables.map((x) => <Garder key={x.kind} {...x} />)}
      </div>
    )
  }
  if (v.perimee) return <Alert level="warning">Le dossier a été reconstruit depuis cette revue. Relancez-la pour l’appliquer.</Alert>
  return (
    <div className="decision">
      {r.restants.length > 0 && <><h4>Ce qui reste à votre charge</h4><Remarques items={r.restants} /></>}
      {!edite ? (
        <div className="row">
          <button className="valider" disabled={occupe || !r.changes.length} onClick={() => decider('accepter')}>Accepter les versions révisées</button>
          <button disabled={occupe} onClick={() => decider('garder')}>Garder mes versions</button>
          <button disabled={occupe} onClick={() => setEdite(true)}>Modifier à la main</button>
        </div>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); decider('modifier', textes) }}>
          <p className="muted">Partez des versions révisées. Vos mots sont gardés tels quels ; un nombre ou un nom que le vérificateur ne retrouve pas est seulement signalé.</p>
          {sections.map((s) => <Text key={s.id} label={`${s.doc} : ${s.titre}`} rows={4} value={textes[s.id] ?? s.apres} onChange={(x) => setTextes((old) => ({ ...old, [s.id]: x }))} />)}
          <div className="row"><button className="valider" disabled={occupe}>Enregistrer mes textes</button><button type="button" disabled={occupe} onClick={() => setEdite(false)}>Annuler</button></div>
        </form>
      )}
    </div>
  )
}

/** Une version acceptée ne rejoint les textes réutilisables que si la personne le demande. */
function Garder({ kind, label, text }: { kind: string; label: string; text: string }) {
  const [etat, setEtat] = useState<'' | 'fait'>('')
  const [avis, setAvis] = useState<string[]>([])
  const [erreur, setErreur] = useState('')
  const garder = (confirm: boolean) => post<{ saved: boolean; warnings: string[] }>(`/snippets/${kind}`, { text, confirm })
    .then((r) => { setAvis(r.warnings); setErreur(''); if (r.saved) setEtat('fait') }, (e: Error) => setErreur(e.message))
  if (etat) return <p className="muted" role="status">« {label} » est gardé dans vos textes réutilisables.</p>
  return (
    <>
      {avis.length > 0 && <Alert level="warning">Ce texte contient {avis.join(', ')}. <button onClick={() => garder(true)}>Garder quand même</button></Alert>}
      {erreur && <Alert level="error">{erreur}</Alert>}
      {!avis.length && <button onClick={() => garder(false)}>Garder pour réutiliser : {label}</button>}
    </>
  )
}
