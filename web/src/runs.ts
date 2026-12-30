import { useSyncExternalStore } from 'react'
import { call, post } from './api'

/** Les agents de dépôt en cours, connus de toutes les pages : le bouton « Arrêter » en dépend. */
/** `relecture` : tout est rempli, l'agent attend l'accord et rien n'est encore envoyé. */
export interface Active { id: string; name: string; relecture: boolean }

let runs: Active[] = []
const listeners = new Set<() => void>()
const stopped = new Set<() => void>()

export function setRuns(next: Active[]) {
  if (next.length === runs.length && next.every((r, i) => r.id === runs[i].id && r.relecture === runs[i].relecture)) return
  runs = next
  listeners.forEach((f) => f())
}
/** Ce qu'un écran vient d'apprendre sur un agent. */
export const mark = (run: Active, running: boolean) => setRuns([...runs.filter((r) => r.id !== run.id), ...(running ? [run] : [])])
export const refresh = async () => setRuns((await call<{ runs: Active[] }>('/portal/actifs')).runs)
export async function stop(id: string) {
  setRuns((await post<{ runs: Active[] }>(`/portal/${id}/stop`)).runs)
  stopped.forEach((f) => f())
}
/** Prévient l'écran Envoi qu'un agent vient d'être arrêté. */
export const onStop = (f: () => void) => { stopped.add(f); return () => { stopped.delete(f) } }
export const useRuns = () => useSyncExternalStore((f) => { listeners.add(f); return () => { listeners.delete(f) } }, () => runs)
