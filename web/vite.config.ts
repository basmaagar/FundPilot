import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig, type Plugin } from 'vite'

/** `virtual:programmes` : nom et première source de chaque programme, lus dans kb/programs.json (la base du moteur) à la construction.
    Pas d'appel à l'API : /api/programme choisirait un programme par défaut dans la session dès l'accueil. */
function programmes(): Plugin {
  const file = fileURLToPath(new URL('../kb/programs.json', import.meta.url))
  interface Source { id: string; title: string; url: string; date: string }
  interface Program { id: string; name: string; name_fr?: string; sources: { source_id: string }[] }
  return {
    name: 'programmes',
    resolveId: (id) => (id === 'virtual:programmes' ? '\0programmes' : undefined),
    load(id) {
      if (id !== '\0programmes') return
      this.addWatchFile(file)
      const kb = JSON.parse(readFileSync(file, 'utf8')) as { sources: Source[]; programs: Program[] }
      return `export default ${JSON.stringify(kb.programs.map((p) => {
        const s = kb.sources.find((x) => x.id === p.sources[0].source_id)!
        return { id: p.id, name: p.name_fr || p.name, name_en: p.name, source: { title: s.title, url: s.url, date: s.date } }
      }))}`
    },
  }
}

// Développement : http://127.0.0.1:5173, les appels /api vont à l'API locale (python -m api).
// Les polices viennent de static/fonts (déjà dans le projet) : rien n'est chargé depuis Internet.
export default defineConfig({
  plugins: [programmes()],
  server: { host: '127.0.0.1', port: 5173, strictPort: true, fs: { allow: ['..'] }, proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { target: 'es2022', assetsInlineLimit: 0 },
})
