/* Trier et filtrer les programmes sur l'écran Choix. Les mots et les repères sont ceux de kb/financement.py (web/tests/test_choix.py le vérifie).
   Un tri d'affichage seulement : rien ici ne calcule ni ne change un verdict. */
import type { Programme } from 'virtual:programmes'

export type Mots = [fr: string, en: string]
export const TYPES: Record<string, Mots> = {
  pret: ['Prêt', 'Loan'], garantie: ['Garantie de crédit', 'Credit guarantee'], subvention: ['Subvention ou prime', 'Grant or premium'], pret_honneur: ["Prêt d'honneur", 'Honour loan'],
  fonds_propres: ['Fonds propres', 'Equity'], concours: ['Concours', 'Competition'], appui_non_financier: ['Appui non financier', 'Non-financial support'],
}
export const BESOINS: Record<string, { mots: Mots; types: string[] }> = {
  financement_bancaire: { mots: ['Financement bancaire', 'Bank financing'], types: ['pret', 'garantie'] },
  subvention: { mots: ['Subvention', 'Grant'], types: ['subvention'] },
  accompagnement: { mots: ['Accompagnement', 'Support'], types: ['appui_non_financier'] },
  pret_honneur: { mots: ["Prêt d'honneur", 'Honour loan'], types: ['pret_honneur'] },
}
/** En mois, bornes comprises. */
export const DUREES: Record<string, { mots: Mots; de: number; a: number }> = {
  court: { mots: ['Court (12 mois au plus)', 'Short (up to 12 months)'], de: 0, a: 12 },
  moyen: { mots: ["Moyen (plus d'un an, jusqu'à 7 ans)", 'Medium (over one year, up to 7 years)'], de: 13, a: 84 },
  long: { mots: ['Long (plus de 7 ans)', 'Long (over 7 years)'], de: 85, a: Infinity },
}
const CREDITS = ['pret', 'garantie', 'pret_honneur']

export const repond = (p: Programme, besoin: string) => !!besoin && p.types.some((t) => BESOINS[besoin].types.includes(t))
export const estCredit = (p: Programme) => p.types.some((t) => CREDITS.includes(t))

/** 0 : la durée publiée atteint la durée visée ; 1 : on ne peut pas trancher ; 2 : elle n'y va pas. */
export function rangDuree([min, max]: Programme['duree'], visee: string) {
  if (!visee || (min === null && max === null)) return 1
  const { de, a } = DUREES[visee]
  if ((max !== null && max < de) || (min !== null && min > a)) return 2
  return (max !== null && max <= a) || (min !== null && min >= de) || (min !== null && max !== null) ? 0 : 1
}

/** Le besoin d'abord, la durée ensuite ; à égalité, l'ordre de la base. Aucun programme n'est retiré. */
export const classer = (liste: Programme[], besoin: string, duree: string) =>
  [...liste].sort((x, y) => Number(repond(y, besoin)) - Number(repond(x, besoin)) || rangDuree(x.duree, duree) - rangDuree(y.duree, duree))

/** « jusqu'à 84 mois (7 ans) », ou null si rien n'est publié. */
export function dureeEnMots([min, max]: Programme['duree'], en: boolean) {
  const m = (n: number) => `${n} ${en ? 'months' : 'mois'}${n >= 24 && n % 12 === 0 ? ` (${n / 12} ${en ? 'years' : 'ans'})` : ''}`
  if (min !== null && max !== null) return en ? `from ${m(min)} to ${m(max)}` : `de ${m(min)} à ${m(max)}`
  if (max !== null) return (en ? 'up to ' : "jusqu'à ") + m(max)
  return min === null ? null : (en ? 'from ' : 'à partir de ') + m(min)
}
