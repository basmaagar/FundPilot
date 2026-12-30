declare module 'virtual:programmes' {
  /** Titre et date en français ; `_en` : ceux de l'interface en anglais. */
  export interface Source { title: string; title_en: string; url: string; date: string; date_en: string }
  export interface Programme { id: string; name: string; name_en: string; source: Source; /** Délai annoncé par une source. `what` dit ce qu'il mesure ; `to_applicant` : c'est la réponse au demandeur, celle que le suivi surveille. */
    delay: { days: number; what: string; to_applicant: boolean; source: Source } | null }
  const list: Programme[]
  export default list
}
