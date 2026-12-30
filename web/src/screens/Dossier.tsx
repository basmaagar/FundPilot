import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, post, upload, useView } from '../api'
import type { Cv, Desk, DossierView, Value } from '../types'
import { Alert, Checks, Expander, FilePick, Loading, ProfileFields, Progress, Screen, Select, short, Text } from '../ui'
import Help from './Help'
import Revue from './Revue'
import Snippets from './Snippets'

type Act = (fn: () => Promise<DossierView>) => Promise<boolean>

export default function Dossier() {
  const { view: v, error, busy, act, reload } = useView<DossierView>('/dossier', (x) => (x.desks.some((d) => d.build?.running) ? 700 : null))
  const go = useNavigate()
  if (!v) return <Loading error={error} retry={reload} />
  const choose = (ids: string[]) => act(() => post('/dossier/programmes', { ids }))
  const free = v.available.filter((p) => !v.selected.includes(p.id))
  const name = (id: string) => v.available.find((p) => p.id === id)?.name ?? id
  return (
    <Screen step={3} eyebrow="Étape 4 · Dossier" title="Préparer votre dossier"
      lede="Choisissez les programmes retenus, répondez aux questions manquantes, puis FundPilot rédige les documents Word en français.">
      {v.verified ? <p className="muted">Identité vérifiée : les dossiers peuvent être préparés et envoyés.</p> : (
        <Alert level="warning">Pour créer votre dossier complet, confirmez d’abord votre identité (étape 3). <div className="row"><button className="primary" onClick={() => go('/identite')}>Vérifier mon identité</button></div></Alert>
      )}
      {v.route && <Alert>Depuis votre objectif : <strong>{v.route}</strong>. Les programmes de cette piste sont déjà retenus ci-dessous.</Alert>}
      <h2>Programmes retenus</h2>
      {v.selected.length > 0 && <ul className="tags">{v.selected.map((id) => <li key={id}>{name(id)}<button disabled={busy} aria-label={`Retirer ${name(id)}`} onClick={() => choose(v.selected.filter((x) => x !== id))}>×</button></li>)}</ul>}
      <Select label="Ajouter un programme" value="" empty="Choisir…" options={free.map((p) => ({ value: p.id, label: short(p.name) }))} onChange={(id) => id && choose([...v.selected, id])}
        help="Seuls les programmes pour lesquels FundPilot sait rédiger des documents sont proposés." />
      {!v.selected.length && <Alert>Choisissez au moins un programme. Pour comparer, ouvrez « Comparer tous les programmes » plus bas, ou revenez à l’étape Choix pour qu’on vous propose les meilleures pistes.</Alert>}
      {v.known.length > 0 && <p className="muted"><strong>Déjà repris de votre projet et de votre identité :</strong> {v.known.join(' · ')}</p>}
      <Expander title="Compléter mon profil"><Profile v={v} act={act} busy={busy} /></Expander>
      <Feedback v={v} error={error} />
      {v.desks.map((d) => <DeskCard key={d.id} d={d} v={v} act={act} busy={busy} open={v.desks.length === 1} reload={reload} />)}
      {v.desks.length > 0 && <Snippets items={v.snippets} act={act} busy={busy} />}
      <div className="row end">
        <button onClick={() => go('/identite')}>Retour</button>
        <button className="primary" disabled={!v.can_send} title={v.can_send ? undefined : 'Construisez d’abord au moins un dossier.'} onClick={() => go('/envoi')}>Continuer : envoi</button>
      </div>
      <Help version={v.known.join('|')} />
    </Screen>
  )
}

/** Le résultat de la dernière action, là où l'on regarde. */
function Feedback({ v, error }: { v: DossierView; error: string }) {
  return <>{error && <Alert level="error">{error}</Alert>}{v.message && !error && <Alert level="success">{v.message}</Alert>}{v.errors.map((e) => <Alert key={e} level="error">{e}</Alert>)}</>
}

function Profile({ v, act, busy }: { v: DossierView; act: Act; busy: boolean }) {
  const [values, setValues] = useState<Record<string, Value>>({})
  return (
    <form onSubmit={async (e) => { e.preventDefault(); if (await act(() => post('/dossier/profile', values))) setValues({}) }}>
      <p className="muted">Remplissez ce que vous savez et laissez le reste : le vérificateur indique alors ce qui reste à confirmer au lieu de deviner.</p>
      <ProfileFields groups={v.profile} values={values} onChange={(k, x) => setValues((old) => ({ ...old, [k]: x }))} />
      <button className="primary" disabled={busy}>Enregistrer mon profil</button>
    </form>
  )
}

function DeskCard({ d, v, act, busy, open, reload }: { d: Desk; v: DossierView; act: Act; busy: boolean; open: boolean; reload: () => void }) {
  const [start] = useState(open)
  const [mode, setMode] = useState<'plan' | 'questions'>('plan')
  const base = `/dossier/${d.id}/`
  const chosen = d.documents.filter((x) => x.chosen).map((x) => x.id)
  const running = !!d.build?.running
  const build = (gaps: boolean) => act(() => post(base + 'build', { gaps }))
  return (
    <Expander open={start} title={`${d.name} : ${d.documents.length} document(s) que FundPilot peut rédiger`}>
      {!d.published && <p className="muted">Aucune liste officielle de documents n’est publiée pour ce programme : la liste ci-dessous mélange documents rapportés et usuels. Confirmez-la auprès de la banque.</p>}
      <Checks label="Documents à construire" options={d.documents.map((x) => ({ value: x.id, label: x.label }))} value={chosen} onChange={(ids) => act(() => post(base + 'documents', { ids }))} />

      <fieldset className="radios">
        <legend>Comment voulez-vous fournir les informations du projet ?</legend>
        <label className="check"><input type="radio" name={'mode' + d.id} checked={mode === 'plan'} onChange={() => setMode('plan')} />Téléverser mon business plan (.docx, .pdf, .txt)</label>
        <label className="check"><input type="radio" name={'mode' + d.id} checked={mode === 'questions'} onChange={() => setMode('questions')} />Répondre aux questions</label>
      </fieldset>
      {mode === 'plan' && (
        <>
          <FilePick label="business plan" accept=".docx,.pdf,.txt,.md" hint="Word, PDF ou texte · 10 Mo au plus" disabled={busy} onFile={(f) => act(() => upload(base + 'plan', f))} />
          {!v.llm && <p className="muted">Sans clé Gemini, seules les lignes écrites « Libellé : valeur » sont reconnues. Avec une clé, le texte est envoyé à Google Gemini, qui lit aussi le texte libre, et chaque nombre qu’il renvoie doit figurer dans votre document.</p>}
        </>
      )}

      {d.missing > 0 ? <Fiche d={d} act={act} busy={busy} /> : <Alert level="success">Tout ce qu’il faut pour les documents choisis est renseigné.</Alert>}
      {d.reused.length > 0 && <p className="muted">Repris d’un texte validé : {d.reused.join(', ')}.</p>}
      {d.cv && <CvForm key={JSON.stringify({ ...d.cv, tips: 0 })} d={d} cv={d.cv} act={act} busy={busy} />}

      {d.balance.length > 0 && (
        <Alert level="warning">
          Le plan de financement n’est pas équilibré (besoins et ressources diffèrent). Choisissez comment l’équilibrer :
          <div className="row">{d.balance.map((o) => <button key={o.key} disabled={busy} onClick={() => act(() => post(base + 'balance', { key: o.key }))}>{o.label}</button>)}</div>
        </Alert>
      )}
      {d.pieces.total > 0 && <Pieces d={d} demo={v.demo} act={act} busy={busy} />}

      <h3 style={{ margin: '1.6rem 0 .6rem' }}>Construction</h3>
      <button className="primary" disabled={busy || running || !chosen.length || !v.verified || d.missing > 0} onClick={() => build(false)}>Construire le dossier</button>
      {!v.verified && <p className="muted">L’identité doit être vérifiée pour créer le dossier.</p>}
      {d.missing > 0 && v.verified && chosen.length > 0 && (
        <div style={{ marginTop: '1rem' }}>
          <Expander title="Construire quand même, avec des mentions « À compléter »">
            <p className="muted">Les passages sans information porteront la mention « À compléter » : à remplir à la main avant tout dépôt.</p>
            <button disabled={busy || running} onClick={() => build(true)}>Construire avec des trous</button>
          </Expander>
        </div>
      )}
      <div aria-live="polite">
        {running && <Progress ratio={d.build!.fraction} text={d.build!.text} />}
        <Papers d={d} />
        {d.build?.error && <Alert level="error">{d.build.error}</Alert>}
      </div>
      {d.out && !running && <Out d={d} />}
      {d.revue.possible && !running && <Revue d={d} onChange={reload} />}
    </Expander>
  )
}

/** L'état de chaque document choisi. Le serveur met les documents en page l'un après l'autre entre 60 % et 95 % de la construction (dossier/agent.py). */
function Papers({ d }: { d: Desk }) {
  const docs = d.documents.filter((x) => x.chosen)
  if (!docs.length) return null
  const b = d.build?.running ? d.build : null
  const built = !b && d.out?.total === docs.length
  const done = built ? docs.length : b && b.fraction >= 0.6 ? Math.min(docs.length, Math.round(((b.fraction - 0.6) / 0.35) * docs.length)) : 0
  const state = (i: number) => (i < done ? 'ready' : b && i === done ? 'now' : 'wait')
  const word = { ready: ['✓', built && d.out!.ready < d.out!.total ? 'Construit' : 'Prêt'], now: ['…', 'En cours'], wait: ['–', 'En attente'] }
  return (
    <div className="papers">
      <div className={`slot${b ? ' on' : ''}`} aria-hidden="true"><div className="sheets"><i /><i /><i /></div></div>
      <div>
        <p><strong>{done} sur {docs.length}</strong></p>
        <ul>{docs.map((x, i) => <li key={x.id} className={state(i)}><span aria-hidden="true">{word[state(i)][0]}</span><span>{x.label}</span><span>{word[state(i)][1]}</span></li>)}</ul>
      </div>
    </div>
  )
}

const REUSED = 'Repris d’un texte validé : vous pouvez encore le modifier.'

function Fiche({ d, act, busy }: { d: Desk; act: Act; busy: boolean }) {
  const [typed, setTyped] = useState<Record<string, string>>({})
  const base = `/dossier/${d.id}/`
  const value = (k: string, s: string) => typed[k] ?? s
  const answers = () => Object.fromEntries(d.groups.flatMap((g) => g.fields).map((f) => [f.key, value(f.key, f.suggestion)]))
  return (
    <>
      <p><strong>{d.missing} information(s) à renseigner pour ces documents.</strong> Remplissez ce que vous savez, tout en une fois.</p>
      {d.can_suggest && <button disabled={busy} onClick={() => act(() => post(base + 'suggest'))}>{busy ? 'Un instant…' : 'Proposer les textes manquants à partir de mon projet'}</button>}
      {d.has_suggestions && <p className="muted">Les textes préremplis sont des <strong>propositions</strong> tirées de votre projet : relisez-les, corrigez-les. Rien n’est enregistré avant de valider la fiche.</p>}
      <form onSubmit={(e) => { e.preventDefault(); void act(() => post(base + 'fiche', answers())) }}>
        {d.groups.map((g) => (
          <section key={g.label}>
            <h4>{g.label}</h4>
            {g.fields.map((f) => <Text key={f.key} label={f.question} help={f.reused ? REUSED : undefined} value={value(f.key, f.suggestion)} rows={['number', 'int', 'pct'].includes(f.kind) ? undefined : 3} onChange={(x) => setTyped((old) => ({ ...old, [f.key]: x }))} />)}
          </section>
        ))}
        <button className="primary" disabled={busy}>Enregistrer la fiche</button>
      </form>
    </>
  )
}

function CvForm({ d, cv, act, busy }: { d: Desk; cv: Cv; act: Act; busy: boolean }) {
  const [f, setF] = useState(cv)
  const base = `/dossier/${d.id}/`
  const area = (k: keyof Omit<Cv, 'tips' | 'reused'>, label: string, rows: number, placeholder?: string, help?: string) =>
    <Text label={label} rows={rows} value={f[k]} placeholder={placeholder} help={help} onChange={(x) => setF({ ...f, [k]: x })} />
  return (
    <div style={{ marginTop: '1rem' }}>
      <Expander title="CV du porteur : le détailler (optionnel, recommandé)">
        <p className="muted">Sans photo ni numéro de CIN. Plus le CV est précis, plus il est convaincant : il sort en PDF mis en page et en Word. Une ligne par expérience ou par diplôme ; les champs séparés par « | ».</p>
        <button disabled={busy} onClick={() => act(() => post(base + 'cv-profile'))}>Proposer un profil à partir de mes informations</button>
        <form style={{ marginTop: '1rem' }} onSubmit={(e) => { e.preventDefault(); void act(() => post(base + 'cv', f)) }}>
          {area('profile', 'Profil (3 à 4 lignes)', 4, undefined, cv.reused ? REUSED : 'Une proposition est tirée de vos faits : relisez-la et corrigez-la avant d’enregistrer.')}
          {area('experiences', 'Expériences : période | poste | organisme | missions séparées par des ;', 5, '2018-2024 | Responsable de production | Coopérative X, Salé | Pilotage d’une équipe ; Contrôle qualité')}
          {area('education', 'Formation : année | diplôme | établissement', 3, '2016 | Licence en gestion | Université Mohammed V, Rabat')}
          <div className="grid2" style={{ gap: '0 1.2rem' }}>
            {area('skills', 'Compétences clés (séparées par des virgules)', 3)}
            {area('languages', 'Langues : langue : niveau', 3, 'Arabe : langue maternelle, Français : courant')}
            {area('tools', 'Outils et logiciels', 3)}
            {area('achievements', 'Réalisations (une par ligne)', 3)}
          </div>
          <button className="primary" disabled={busy}>Enregistrer le CV</button>
        </form>
        {cv.tips.length > 0 && <p className="muted" style={{ marginTop: '.8rem' }}>Pour un CV plus convaincant : {cv.tips.join(' ; ')}.</p>}
      </Expander>
    </div>
  )
}

function Pieces({ d, demo, act, busy }: { d: Desk; demo: boolean; act: Act; busy: boolean }) {
  const p = d.pieces
  const [bad, setBad] = useState<{ id: string; text: string } | null>(null)
  const put = (id: string, f: File) => {
    setBad(null)
    void act(async () => {
      try { return await upload<DossierView>(`/dossier/${d.id}/pieces/${id}`, f) } catch (e) { setBad({ id, text: (e as Error).message }); throw e }
    })
  }
  return (
    <>
      <h3 style={{ margin: '1.6rem 0 .3rem' }}>Pièces justificatives à joindre</h3>
      <Progress ratio={p.ratio} text={`${p.provided} pièce(s) sur ${p.total} jointes${p.missing_required ? ` · ${p.missing_required} obligatoire(s) manquante(s)` : ''}`} />
      <p className="muted">Elles n’empêchent ni la construction du dossier ni l’envoi : celles que vous avez déjà sont jointes, les autres sont listées dans le plan de financement et dans le rapport. Les fichiers restent dans la mémoire du serveur, jamais sur disque : recharger la page les efface.</p>
      <div className="grid2 pieces">
        {p.items.map((x) => (
          <div className="card" key={x.id}>
            <p><strong>{x.label}</strong><br /><small>{x.tag}{x.help && ` · ${x.help}`}</small></p>
            {x.file ? (
              <Alert level="success">Jointe : {x.file.name} ({x.file.kb} Ko) <button className="link" disabled={busy} aria-label={`Retirer ${x.label}`} onClick={() => act(() => call(`/dossier/${d.id}/pieces/${x.id}`, { method: 'DELETE' }))}>Retirer</button></Alert>
            ) : <FilePick label={x.label} accept=".pdf,.png,.jpg,.jpeg" hint="PDF, PNG ou JPEG · 10 Mo au plus" disabled={busy} onFile={(f) => put(x.id, f)} />}
            {bad?.id === x.id && !x.file && <Alert level="error">{bad.text}</Alert>}
          </div>
        ))}
      </div>
      {demo && (
        <Expander title="Mode démonstration : pièces spécimen">
          <p className="muted">Génère des pièces <strong>fictives</strong>, marquées « SPÉCIMEN - DÉMONSTRATION » sur chaque page, sans en-tête ni cachet d’aucun organisme. Réservé aux essais avec une identité synthétique. La copie de la CIN n’est jamais générée.</p>
          <button disabled={busy} onClick={() => act(() => post(`/dossier/${d.id}/specimens`))}>Joindre les pièces spécimen manquantes</button>
        </Expander>
      )}
    </>
  )
}

function Out({ d }: { d: Desk }) {
  const o = d.out!
  return (
    <section style={{ marginTop: '1.4rem' }} aria-label="Documents construits">
      <p><strong>{o.ready} documents sur {o.total} sont complets.</strong> Ouvrez d’abord le rapport.</p>
      {o.findings.map((f) => <Alert key={f.text} level={f.level === 'error' ? 'error' : 'warning'}>{f.text}</Alert>)}
      <div className="row">{o.files.map((n) => <a key={n} className="button" href={`/api/dossier/${d.id}/files/${encodeURIComponent(n)}`} download={n}>{n}</a>)}</div>
      <p className="muted">Pack d’envoi : {o.files.length} fichier(s) du dossier{o.pieces > 0 && ` + ${o.pieces} pièce(s) justificative(s)`}. Il est joint quand vous demandez l’envoi par e-mail.{d.pieces.total > 0 && ' L’index des pièces dans le plan de financement se met à jour à la prochaine construction.'}</p>
    </section>
  )
}
