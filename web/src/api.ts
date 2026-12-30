import { useCallback, useEffect, useRef, useState } from 'react'

export class ApiError extends Error {}

interface Call { method?: string; json?: unknown; form?: FormData }

// Jeton de la session : gardé en mémoire seulement, le temps de la page. Demandé au premier appel qui en a besoin.
let token: Promise<string> | null = null
const getToken = () => (token ??= fetch('/api/session/token').then(async (r) => { if (!r.ok) throw new Error(); return ((await r.json()) as { token: string }).token }).catch((e) => { token = null; throw e }))
/** L'API le demande pour écrire, et pour suivre l'agent de dépôt, la revue et la caméra. */
const guarded = (method: string, path: string) => method !== 'GET' || /^\/(portal|identity\/live|revue)/.test(path)

async function ask(path: string, opt: Call, again = true): Promise<Response> {
  const method = opt.method ?? (opt.json !== undefined || opt.form ? 'POST' : 'GET')
  const headers: Record<string, string> = method === 'GET' ? {} : { 'X-FundPilot': '1' }
  if (opt.json !== undefined) headers['Content-Type'] = 'application/json'
  if (guarded(method, path)) headers['X-FundPilot-Token'] = await getToken()
  const r = await fetch('/api' + path, { method, headers, body: opt.form ?? (opt.json !== undefined ? JSON.stringify(opt.json) : undefined) })
  if (again && r.status === 403 && (await r.clone().json().catch(() => null))?.code === 'jeton') {
    token = null // l'API a redémarré, ou la session a expiré : un nouveau jeton, une seule fois
    return ask(path, opt, false)
  }
  return r
}

/** Un appel à l'API locale. L'erreur porte le texte français du serveur. */
export async function call<T>(path: string, opt: Call = {}): Promise<T> {
  let r: Response
  try {
    r = await ask(path, opt)
  } catch {
    throw new ApiError('Le serveur FundPilot ne répond pas. Vérifiez qu’il est lancé (python -m api), puis réessayez.')
  }
  const data = await r.json().catch(() => null)
  if (!r.ok || data === null) throw new ApiError(data?.error ?? 'Le serveur a renvoyé une réponse inattendue. Réessayez.')
  return data as T
}

/** La dernière image de la caméra, ou null s'il n'y en a pas encore. */
export async function frame(): Promise<Blob | null> {
  const r = await ask('/identity/live/frame', {}).catch(() => null)
  return r?.status === 200 ? r.blob() : null
}

export const post = <T>(path: string, json: unknown = {}) => call<T>(path, { json })

export function upload<T>(path: string, file: Blob, name = 'photo.jpg') {
  const form = new FormData()
  form.append('file', file, file instanceof File ? file.name : name)
  return call<T>(path, { form })
}

export interface View<T> {
  view: T | null
  error: string
  busy: boolean
  /** Lance une action qui renvoie la vue à jour. Vrai si elle a réussi. */
  act: (fn: () => Promise<T>) => Promise<boolean>
  run: (fn: () => Promise<unknown>) => Promise<boolean>
  reload: () => void
  setError: (e: string) => void
}

/** L'état d'un écran : la vue du serveur, une action à la fois, et un relevé régulier facultatif (`every`, en ms). */
export function useView<T>(path: string, every?: (v: T) => number | null): View<T> {
  const [view, setView] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const turn = useRef(0) // une action rend périmé tout relevé parti avant elle
  const working = useRef(0)
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])

  const read = useCallback(async () => {
    const mine = turn.current
    try {
      const v = await call<T>(path)
      if (alive.current && mine === turn.current) { setView(v); setError((e) => (e.startsWith('Le serveur') ? '' : e)) }
    } catch (e) {
      if (alive.current && mine === turn.current) setError((e as Error).message)
    }
  }, [path])

  const run = useCallback((fn: () => Promise<unknown>, keep = false) => {
    working.current++
    turn.current++
    setBusy(true)
    const job = async () => {
      setError('')
      try {
        const v = await fn()
        if (alive.current && keep) setView(v as T)
        return true
      } catch (e) {
        if (alive.current) setError((e as Error).message)
        return false
      } finally {
        turn.current++
        working.current--
        if (alive.current && !working.current) setBusy(false)
      }
    }
    const mine = queue.current.then(job) // l'une après l'autre, dans l'ordre des gestes
    queue.current = mine
    return mine
  }, [])

  useEffect(() => { void read() }, [read])
  const delay = view && every ? every(view) : null
  useEffect(() => {
    if (!delay) return
    let stop = false, t = 0
    const loop = () => { t = window.setTimeout(async () => { if (!working.current) await read(); if (!stop) loop() }, delay) }
    loop()
    return () => { stop = true; clearTimeout(t) }
  }, [delay, read])

  return { view, error, busy, act: useCallback((fn) => run(fn, true), [run]), run: useCallback((fn) => run(fn), [run]), reload: read, setError }
}

/** « 1 500 000 », « 2,5 » → nombre ; vide → null ; autre chose → NaN. */
export function toNumber(text: string): number | null {
  const t = text.replace(/[\s\u00a0\u202f]/g, '').replace(',', '.')
  return t === '' ? null : /^\d+(\.\d+)?$/.test(t) ? Number(t) : NaN
}
