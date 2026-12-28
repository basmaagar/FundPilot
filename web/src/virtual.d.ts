declare module 'virtual:programmes' {
  export interface Programme { id: string; name: string; name_en: string; source: { title: string; url: string; date: string } }
  const list: Programme[]
  export default list
}
