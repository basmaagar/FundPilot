import { useState } from 'react'
import { call, post } from '../api'
import type { DossierView, Snippet } from '../types'
import { Alert, Expander, Switch, Text } from '../ui'

/** Textes validés une fois, repris dans les autres dossiers. Rien n'est gardé sans un clic. */
export default function Snippets({ items, act, busy }: { items: Snippet[]; act: (fn: () => Promise<DossierView>) => Promise<boolean>; busy: boolean }) {
  const [typed, setTyped] = useState<Record<string, string>>({})
  const [ask, setAsk] = useState<{ kind: string; found: string[] } | null>(null)
  const value = (s: Snippet) => typed[s.kind] ?? (s.text || s.current)
  const forget = (kind: string) => setTyped(({ [kind]: _, ...rest }) => rest)
  const save = (s: Snippet, sure: boolean) => act(async () => {
    const r = await post<{ saved: boolean; warnings: string[] }>(`/snippets/${s.kind}`, { text: value(s), confirm: sure })
    setAsk(r.saved ? null : { kind: s.kind, found: r.warnings })
    if (r.saved) forget(s.kind)
    return call<DossierView>('/dossier')
  })
  const remove = (path: string) => act(async () => { await call(path, { method: 'DELETE' }); setAsk(null); return call<DossierView>('/dossier') })
  return (
    <Expander title="Textes réutilisables">
      <p className="muted">Validez un texte une fois : il sera proposé dans vos autres dossiers, où vous pourrez encore le modifier. Rien n’est gardé sans votre clic. Les textes enregistrés restent dans un fichier de cet ordinateur ; désactiver « Réutiliser » efface le texte enregistré.</p>
      {items.map((s) => (
        <section key={s.kind} aria-label={s.label}>
          <Text label={s.label} rows={3} value={value(s)} help={s.saved_on ? `Enregistré le ${s.saved_on.split('-').reverse().join('/')}` : 'Pas encore enregistré'}
            onChange={(x) => { setTyped((old) => ({ ...old, [s.kind]: x })); setAsk(null) }} />
          {ask?.kind === s.kind ? (
            <Alert level="warning">Ce texte contient {ask.found.join(', ')}. L’enregistrer quand même sur cet ordinateur ?
              <div className="row"><button disabled={busy} onClick={() => save(s, true)}>Enregistrer quand même</button><button onClick={() => setAsk(null)}>Annuler</button></div>
            </Alert>
          ) : (
            <div className="row">
              <button disabled={busy || !value(s).trim() || value(s) === s.text} aria-label={`Enregistrer pour réutiliser : ${s.label}`} onClick={() => save(s, false)}>Enregistrer pour réutiliser</button>
              <Switch on={!!s.text} label={`Réutiliser : ${s.label}`} disabled={busy || (!s.text && !value(s).trim())}
                onChange={(on) => { if (on) void save(s, false); else { setTyped((old) => ({ ...old, [s.kind]: value(s) })); void remove(`/snippets/${s.kind}`) } }}>Réutiliser</Switch>
            </div>
          )}
        </section>
      ))}
      {items.some((s) => s.text) && (
        <div className="row">
          <a className="button" href="/api/snippets/export" download="fundpilot-textes.json">Exporter (JSON)</a>
          <button disabled={busy} onClick={() => { if (confirm('Supprimer tous les textes réutilisables ?')) { setTyped({}); void remove('/snippets') } }}>Tout supprimer</button>
        </div>
      )}
    </Expander>
  )
}
