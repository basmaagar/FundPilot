import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { build, defineConfig, type Plugin, type Rolldown } from 'vite'

/** `virtual:programmes` : nom, types, plafond, durée, délai annoncé et ce qu'il mesure, s'il existe, et première source de chaque programme, lus dans kb/programs.json (la base du moteur) à la construction.
    Pas d'appel à l'API : /api/programme choisirait un programme par défaut dans la session dès l'accueil. */
function programmes(): Plugin {
  const file = fileURLToPath(new URL('../kb/programs.json', import.meta.url))
  interface Source { id: string; title: string; title_fr?: string; url: string; date: string }
  interface Program { id: string; name: string; name_fr?: string; type_principal: string | null; type_secondaire: string | null; funding_max_mdh: number | null; duree_min_mois: number | null; duree_max_mois: number | null; delai?: { days: number | null; quoi: { fr: string } | null; au_demandeur: boolean; source: string }; sources: { source_id: string }[] }
  return {
    name: 'programmes',
    resolveId: (id) => (id === 'virtual:programmes' ? '\0programmes' : undefined),
    load(id) {
      if (id !== '\0programmes') return
      this.addWatchFile(file)
      const kb = JSON.parse(readFileSync(file, 'utf8')) as { sources: Source[]; programs: Program[] }
      return `export default ${JSON.stringify(kb.programs.map((p) => {
        const source = (id: string) => { const s = kb.sources.find((x) => x.id === id)!; return { title: s.title_fr || s.title, title_en: s.title, url: s.url, date: s.date.split('-').reverse().join('/'), date_en: s.date } }
        const delay = p.delai?.days ? { days: p.delai.days, what: p.delai.quoi!.fr, to_applicant: p.delai.au_demandeur, source: source(p.delai.source) } : null
        return { id: p.id, name: p.name_fr || p.name, name_en: p.name, source: source(p.sources[0].source_id), delay,
          types: [p.type_principal, p.type_secondaire].filter(Boolean), plafond: p.funding_max_mdh, duree: [p.duree_min_mois, p.duree_max_mois] }
      }))}`
    },
  }
}

/** `dist/telephone.html` : la page du téléphone en un seul fichier, polices comprises. Le serveur de transfert (storage/handoff.py) ne livre
    qu'une page, sans autre fichier : rien ne doit rester à aller chercher. */
function telephone(): Plugin {
  const at = (p: string) => fileURLToPath(new URL(p, import.meta.url))
  const read = (p: string) => readFileSync(at(p), 'utf8')
  const FONTS = ['cormorant-garamond-latin-500-normal', 'hanken-grotesk-latin-400-normal', 'hanken-grotesk-latin-500-normal', 'hanken-grotesk-latin-600-normal']
  return {
    name: 'telephone',
    apply: 'build',
    async generateBundle() {
      const tokens = read('./src/styles/tokens.css').replace(/@font-face \{.*?\}\r?\n/gs, (face) => {
        const name = /fonts\/([\w-]+)\.woff2/.exec(face)![1]
        if (!FONTS.includes(name)) return ''
        const data = readFileSync(at(`../static/fonts/${name}.woff2`)).toString('base64')
        return face.replace(/url\([^)]*\)/, () => `url(data:font/woff2;base64,${data})`)
      })
      // phone.ts et ce qu'il importe (visage.ts), en un seul morceau
      const made = await build({ configFile: false, logLevel: 'warn', build: { write: false, minify: false, target: 'es2020', modulePreload: false, rolldownOptions: { input: at('./src/phone/phone.ts') } } }) as Rolldown.RolldownOutput
      const script = made.output[0].code
      const style = [tokens, read('./src/styles.css'), read('./src/styles/visage.css'), read('./src/phone/phone.css')].join('\n')
      this.emitFile({ type: 'asset', fileName: 'telephone.html', source: read('./src/phone/index.html').replace('/*STYLE*/', () => style).replace('/*SCRIPT*/', () => script) })
    },
  }
}

// Développement : http://127.0.0.1:5173, les appels /api vont à l'API locale (python -m api).
// Les polices viennent de static/fonts (déjà dans le projet) : rien n'est chargé depuis Internet.
export default defineConfig({
  plugins: [programmes(), telephone()],
  server: { host: '127.0.0.1', port: 5173, strictPort: true, fs: { allow: ['..'] }, proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { target: 'es2022', assetsInlineLimit: 0 },
})
