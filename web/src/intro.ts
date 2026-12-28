/** L'entrée du site : à la toute première visite, « / » présente d'abord la page « Le concept ». */
import { call } from './api'
import type { TrackerView } from './types'

const KEY = 'fundpilot.visited' // le seul objet gardé dans le navigateur : « 1 », aucune donnée personnelle

/** Vrai seulement si le navigateur sait garder la clé et ne l'a pas : sans stockage, on ne pourrait jamais la poser et la redirection reviendrait sans fin. */
function unseen() {
  try {
    if (localStorage.getItem(KEY) !== null) return false
    localStorage.setItem(KEY + '.essai', '1')
    localStorage.removeItem(KEY + '.essai')
    return true
  } catch {
    return false
  }
}

export function markVisited() {
  try { localStorage.setItem(KEY, '1') } catch { /* stockage indisponible : l'accueil s'affichera sans redirection */ }
}

// Décidé une fois, au chargement de la page : jamais pour un lien profond, ni en revenant à l'accueil depuis un autre écran.
// VITE_INTRO=0 (web/.env.e2e) retire la redirection de la construction qui sert aux parcours automatiques.
let due = import.meta.env.VITE_INTRO !== '0' && location.pathname === '/' && unseen()
export const introDue = () => due

/** Première visite confirmée : aucune demande dans le Suivi. Si le serveur ne répond pas, l'accueil s'affiche (et dit l'erreur). */
export async function isFirstVisit() {
  const first = await call<TrackerView>('/tracker').then((v) => v.applications.length === 0, () => false)
  due = false
  return first
}
