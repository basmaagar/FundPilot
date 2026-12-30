import { Fragment, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { call, post, useView } from '../api'
import { mark, onStop } from '../runs'
import type { Counter, Missing, PortalView, Run, Sent, Transmis } from '../types'
import { Alert, Check, Expander, FilePick, Loading, nb, Screen, Select, Text } from '../ui'
import Help from './Help'

type Act = (fn: () => Promise<Counter>) => Promise<boolean>

export default function Send() {
  const { view: v, error, reload } = useView<PortalView>('/portal')
  const go = useNavigate()
  if (!v) return <Loading error={error} retry={reload} />
  return (
    <Screen step={4} eyebrow="Étape 5 · Envoi" title="Envoyer votre dossier"
      lede="L’agent remplit le formulaire du portail avec votre identité vérifiée et vos documents. Rien ne part sans votre accord.">
      {error && <Alert level="error">{error}</Alert>}
      {!v.counters.length && <Alert>Aucun dossier n’est encore construit. Revenez à l’étape Dossier.</Alert>}
      {v.counters.map((c) => <Desk key={c.id} id={c.id} name={c.name} />)}
      {v.deliveries.length > 0 && (
        <>
          <h2>E-mails</h2>
          {v.deliveries.map((d, i) => <p key={i}>{d.status} : {d.programmes.join(', ')} → @{d.domain}{d.detail && ` (${d.detail})`}</p>)}
          <button onClick={reload}>Actualiser le statut</button>
        </>
      )}
      <div className="row end"><button onClick={() => go('/dossier')}>Retour au dossier</button></div>
      <Help version="envoi" />
    </Screen>
  )
}

/** Un programme : le formulaire d'avant départ, l'agent en direct, puis le résultat. */
function Desk({ id, name }: { id: string; name: string }) {
  const { view: c, error, busy, act, reload } = useView<Counter>(`/portal/${id}`, (x) => (x.run?.running ? 1500 : null))
  const running = c?.run?.running
  const relecture = c?.run?.pending?.type === 'approve'
  useEffect(() => { if (c) mark({ id, name, relecture }, !!running) }, [id, name, running, relecture, !c])
  useEffect(() => onStop(reload), [reload])
  return (
    <section aria-label={name}>
      <h2>{name}</h2>
      {error && <Alert level="error">{error} {!c && <button className="link" onClick={reload}>Réessayer</button>}</Alert>}
      {!c ? !error && <p className="muted" role="status">Chargement…</p> : (
        <div className="card">
          <p><strong>Soumettre au portail de démonstration</strong></p>
          {!c.has_form ? <p className="muted">Le portail de démonstration n’a pas de formulaire pour ce programme.</p>
            : !c.verified ? <Alert>Vérifiez d’abord votre identité : l’agent n’utilise que des données d’identité vérifiées.</Alert> : (
              <>
                {c.pieces.total > 0 && <p className="muted">Pièces justificatives : {c.pieces.provided} sur {c.pieces.total} jointes. L’agent joint celles que vous avez déposées ; les autres ne bloquent pas la préparation.</p>}
                {c.incomplete && <Alert level="warning">Certains documents sont incomplets (voir le rapport). Vous pouvez essayer, mais le portail risque de refuser la demande.</Alert>}
                {c.run ? <RunView c={c} run={c.run} act={act} busy={busy} /> : c.form && <Preflight c={c} form={c.form} act={act} busy={busy} />}
              </>
            )}
          {c.history.length > 0 && !c.run?.running && (
            <>
              <h4>Soumissions précédentes</h4>
              <ul>{c.history.map((h) => <li key={h.reference} className="muted">{moment(h.at)} {h.reference} {h.verified ? 'récépissé conforme' : 'récépissé NON conforme'} {h.documents} document(s){h.mail && ` | e-mail : ${h.mail}`}</li>)}</ul>
            </>
          )}
        </div>
      )}
    </section>
  )
}

/** Ce que montre une question avant toute saisie. Un choix sans défaut raisonnable (`blank`) reste vide. */
const start = (q: NonNullable<Counter['form']>['questions'][number]) => q.value || (q.kind === 'choice' && !q.blank ? q.options[0] ?? '' : '')

function Preflight({ c, form, act, busy }: { c: Counter; form: NonNullable<Counter['form']>; act: Act; busy: boolean }) {
  const [url, setUrl] = useState(form.url)
  const [to, setTo] = useState(form.to)
  const [consent, setConsent] = useState(form.consent)
  const [answers, setAnswers] = useState(() => Object.fromEntries(form.questions.map((q) => [q.key, start(q)])))
  const miss = c.pieces.missing_required
  return (
    <form onSubmit={(e) => { e.preventDefault(); void act(() => post(`/portal/${c.id}/launch`, { url, to, answers: Object.fromEntries(form.questions.map((q) => [q.key, answers[q.key] ?? start(q)])), consent })) }}>
      <p className="muted">Une fenêtre de navigateur s’ouvre sur cet ordinateur et l’agent remplit le formulaire du portail avec votre identité vérifiée, vos réponses et ces documents. Tout ce qu’il pourrait vous demander est demandé ici, avant le départ. Rien n’est envoyé avant votre approbation. Utilisez uniquement le portail de démonstration avec des données de test.</p>
      <Text label="Adresse du portail" value={url} onChange={setUrl} />
      <Text label="Envoyer un e-mail de confirmation à (facultatif)" value={to} disabled={!form.mail_ok} onChange={setTo}
        help="Envoyé via n8n et Gmail une fois le récépissé du portail lu et conforme à vos données. Il contient la référence, les noms des documents et un numéro de CIN masqué." />
      {!form.mail_ok && <p className="muted">Les e-mails de confirmation nécessitent n8n (FUNDPILOT_N8N_WEBHOOK_URL). La soumission reste enregistrée dans l’historique ci-dessous.</p>}
      {miss.length > 0 && <p className="muted">Le portail exige aussi : {miss.slice(0, 6).join(', ')}{miss.length > 6 && ' ...'}. Vous pouvez lancer sans : l’agent s’arrêtera avant l’envoi et dira ce qui manque.</p>}
      {c.more && <Alert>Pour ce statut juridique, le portail demande aussi les informations ci-dessous. L’agent n’est pas encore parti.</Alert>}
      {form.questions.length > 0 && <h4>{form.questions.length} information(s) que le portail demande et que votre dossier ne contient pas</h4>}
      {form.questions.map((q) => {
        const set = (x: string) => setAnswers((old) => ({ ...old, [q.key]: x }))
        return q.kind === 'choice' && q.options.length ? <Select key={q.key} label={q.question} value={answers[q.key] ?? start(q)} empty={q.blank ? 'Choisir…' : undefined} options={q.options.map((o) => ({ value: o, label: o }))} onChange={set} />
          : <Text key={q.key} label={q.question} value={answers[q.key] ?? start(q)} help={q.hint || undefined} onChange={set} />
      })}
      <Check checked={consent} onChange={setConsent}>J’autorise l’agent à cocher en mon nom les déclarations sur l’honneur et les conditions générales du portail (je les ai lues).</Check>
      <div className="row"><button className="primary" disabled={busy}>{busy ? 'Démarrage…' : 'Lancer l’agent'}</button></div>
      {!c.llm && <p className="muted">Sans clé Gemini, l’agent remplit les formulaires qu’il connaît (règles et appariement des champs). Une clé lui permet de s’adapter à un portail inconnu.</p>}
    </form>
  )
}

function RunView({ c, run, act, busy }: { c: Counter; run: Run; act: Act; busy: boolean }) {
  const approve = (yes: boolean) => act(() => post(`/portal/${c.id}/approve`, { yes, empreinte: run.pending?.transmis?.empreinte }))
  const r = run.result
  return (
    <>
      {run.policy && <p className="muted">Agent : {run.policy === 'gemini' ? 'Gemini (appels d’outils, s’adapte aux formulaires inconnus)' : 'règles et appariement des champs (sans modèle)'}. Tout ce qu’il pouvait vous demander l’a été avant le départ.</p>}
      {run.fallback && <Alert level="warning">Le modèle n’est plus disponible (quota ou réseau) : l’agent continue avec les règles, sans vous redemander quoi que ce soit.</Alert>}
      {run.running && !run.count && <p role="status" className="muted">L’agent ouvre le portail…</p>}
      {run.count > 0 && (
        <Expander key={String(run.running)} open={run.running} title={`Ce que fait l’agent : ${run.count} appel(s) d’outil${run.running ? ' (en cours)' : ''}`}>
          <ol className="log" reversed>
            {[...run.steps].reverse().map((s) => (
              <li key={s.i} className={s.ok ? '' : 'bad'}>{s.i}. <span className="tick" aria-hidden="true">{s.ok ? '✓' : '!'}</span><span className="sr">{s.ok ? 'réussi' : 'à reprendre'}</span> <code>{s.tool}</code>
                {s.label && ` · ${s.label}`}{s.source && ` · ← ${s.source}`}{s.file && ` · ${s.file}`}{s.error && ` — ${s.error}`}</li>
            ))}
          </ol>
          <p className="muted">Chaque saisie cite le fait dont elle vient. Les valeurs saisies ne sont pas affichées ici.</p>
        </Expander>
      )}
      <div aria-live="assertive">
        {run.pending?.type === 'human' && <Alert level="warning">Une personne doit faire cette étape dans la fenêtre du navigateur : {run.pending.text}</Alert>}
        {run.pending?.type === 'approve' && <Alert level="warning">Tout est rempli et rien n’est encore envoyé. Relisez ce qui sera transmis, puis approuvez ou refusez l’envoi.</Alert>}
      </div>
      {run.pending?.type === 'approve' && (
        <>
          <Review t={run.pending.transmis} text={run.pending.text} mail={run.pending.mail} />
          <div className="row"><button className="primary" disabled={busy} onClick={() => approve(true)}>Approuver et soumettre</button><button disabled={busy} onClick={() => approve(false)}>Ne pas soumettre</button></div>
        </>
      )}
      {r?.status === 'submitted' && (
        <>
          <div className="slip nuit">
            <div className="receipt">
              <p className="eyebrow">Reçu</p>
              <h3>{c.name}</h3>
              <dl><div><dt>Référence</dt><dd>{r.reference}</dd></div><div><dt>Contrôle</dt><dd>{r.verified ? '✓ conforme' : '! à contrôler'}</dd></div></dl>
              <span className="stamp">Déposé</span>
            </div>
          </div>
          <Alert level="success">Soumis. Référence du récépissé : <strong>{r.reference}</strong>{r.verified && ' (vérifiée par rapport à vos données)'}</Alert>
          {r.problems?.map((p) => <Alert key={p} level="error">{p}</Alert>)}
          {r.mail && <Alert level={r.mail.level}>{r.mail.text}</Alert>}
        </>
      )}
      {r?.status === 'needs_info' && <Complete c={c} missing={r.missing!} act={act} busy={busy} />}
      {r?.status === 'stopped' && <Alert level="warning">{r.text} {!!r.steps_done && `${r.steps_done} étape(s) déjà faites restent notées dans le journal.`}</Alert>}
      {(r?.status === 'failed' || r?.status === 'crashed') && <><Alert level="error">{r.text}</Alert>{r.log && <pre>{r.log}</pre>}</>}
      {r && <button disabled={busy} onClick={() => act(() => post(`/portal/${c.id}/close`))}>Fermer cette exécution</button>}
    </>
  )
}

/** L'historique est noté en temps universel, sans fuseau : lu à l'heure locale. */
const moment = (at: string) => new Date(at + (at.endsWith('Z') ? '' : 'Z')).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
const NATURE = { champ: 'Champ', choix: 'Choix', case: 'Case', piece: 'Pièce' }
/** Un long nom de fichier passe à la ligne après « _ », « - » ou « . », jamais au milieu d'un mot. */
const split = (s: string) => s.split(/(?<=[_.-])/).map((x, i) => <Fragment key={i}>{i > 0 && <wbr />}{x}</Fragment>)
const size = (n: number) => (n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} Ko` : `${(n / 1048576).toFixed(1).replace('.', ',')} Mo`)

/** La relecture avant envoi : chaque champ et chaque pièce, valeurs masquées tant que la personne ne demande pas à les voir. */
function Review({ t, text, mail }: { t: Transmis | null; text: string; mail: string | null }) {
  const [show, setShow] = useState(false)
  const list = t?.liste ?? []
  const pages = [...new Set(list.map((x) => x.page))]
  const pieces = list.filter((x) => x.nature === 'piece')
  const value = (x: Sent) => (x.nature === 'case' || show ? nb(x.valeur) : <><span aria-hidden="true">••••••</span><span className="sr">valeur masquée</span></>)
  return (
    <section className="review" aria-label="Ce qui sera transmis">
      <h4>Ce qui sera transmis au portail</h4>
      <p>{list.length - pieces.length} champ(s) et {pieces.length} pièce(s), relevés dans le portail lui-même. Rien d’autre n’est envoyé.{mail && ` Après le récépissé, un e-mail de confirmation part aussi à ${show ? mail : 'l’adresse que vous avez donnée'}.`}</p>
      <Check checked={show} onChange={setShow}>Afficher les valeurs (elles ne sont visibles que sur cet écran)</Check>
      {pages.map((page) => (
        <table key={page} role="table">
          <caption>{page || 'Page du portail'}</caption>
          {/* les rôles sont écrits : empilé sur un téléphone (display: block), le tableau en reste un pour un lecteur d'écran */}
          <thead role="rowgroup"><tr role="row"><th role="columnheader" scope="col">Type</th><th role="columnheader" scope="col">Champ ou pièce</th><th role="columnheader" scope="col">Valeur</th></tr></thead>
          <tbody role="rowgroup">
            {list.filter((x) => x.page === page).map((x, i) => (
              <tr key={i} role="row" data-nature={x.nature}><td role="cell">{NATURE[x.nature]}</td><th role="rowheader" scope="row">{x.libelle}{x.titre && <small>{x.titre}</small>}{x.cache && <small>champ caché dans la page</small>}</th>
                <td role="cell">{x.nature === 'piece' ? <>{split(x.valeur)}{` · ${size(x.taille ?? 0)}`}</> : value(x)}</td></tr>
            ))}
          </tbody>
        </table>
      ))}
      {!!t?.ecarts.length && <Alert level="error">Le portail affiche {t.ecarts.length} valeur(s) que l’agent n’a pas relevée(s) : {t.ecarts.map((x) => x.libelle + (show ? ` (${x.valeur})` : '')).join(', ')}. Vérifiez-les avant d’approuver.</Alert>}
      {t && !t.recapitulatif && <Alert level="warning">Ce portail n’affiche pas de récapitulatif à comparer : contrôlez la liste vous-même.</Alert>}
      {show && <Expander title="Le récapitulatif tel que le portail l’affiche"><pre tabIndex={0}>{text}</pre></Expander>}
    </section>
  )
}

function Complete({ c, missing, act, busy }: { c: Counter; missing: Missing[]; act: Act; busy: boolean }) {
  const [text, setText] = useState<Record<string, string>>(() => Object.fromEntries(missing.filter((m) => m.kind !== 'file' && m.kind !== 'confirm').map((m) => [m.label, m.options[0] ?? ''])))
  const [files, setFiles] = useState<Record<string, File>>({})
  const [consent, setConsent] = useState(false)
  const submit = () => {
    const form = new FormData()
    for (const [k, x] of Object.entries(text)) { form.append('labels', k); form.append('values', x) }
    for (const [k, f] of Object.entries(files)) { form.append('file_labels', k); form.append('files', f, f.name) }
    form.append('consent', String(consent))
    void act(() => call(`/portal/${c.id}/complete`, { form }))
  }
  return (
    <>
      <Alert level="warning">L’agent s’est arrêté AVANT l’envoi : il manque {missing.length} information(s). Complétez-les, puis relancez : rien n’a été envoyé au portail.</Alert>
      <form onSubmit={(e) => { e.preventDefault(); submit() }}>
        {missing.map((m) => {
          const set = (x: string) => setText((old) => ({ ...old, [m.label]: x }))
          if (m.kind === 'confirm') return <Check key={m.label} checked={consent} onChange={setConsent}>J’autorise l’agent à cocher en mon nom les déclarations sur l’honneur et les conditions générales (je les ai lues).</Check>
          if (m.kind === 'file') return <div key={m.label}><p>{m.label} (obligatoire)</p><FilePick label={m.label} accept=".pdf,.png,.jpg,.jpeg" hint="PDF, PNG ou JPEG · 10 Mo au plus" done={files[m.label]?.name} onFile={(f) => setFiles((old) => ({ ...old, [m.label]: f }))} /></div>
          if (m.options.length) return <Select key={m.label} label={m.label} value={text[m.label]} options={m.options.map((o) => ({ value: o, label: o }))} onChange={set} />
          return <Text key={m.label} label={m.label} value={text[m.label]} help={m.hint || undefined} onChange={set} />
        })}
        <div className="row"><button className="primary" disabled={busy}>Compléter et relancer</button></div>
      </form>
    </>
  )
}
