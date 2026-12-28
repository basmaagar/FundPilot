declare module 'virtual:programmes' {
  export interface Source { title: string; url: string; date: string }
  export interface Programme { id: string; name: string; name_en: string; source: Source; delay: { days: number; source?: Source } | null }
  const list: Programme[]
  export default list
}
