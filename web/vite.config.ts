import { defineConfig } from 'vite'

// Développement : http://127.0.0.1:5173, les appels /api vont à l'API locale (python -m api).
// Les polices viennent de static/fonts (déjà dans le projet) : rien n'est chargé depuis Internet.
export default defineConfig({
  server: { host: '127.0.0.1', port: 5173, strictPort: true, fs: { allow: ['..'] }, proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { target: 'es2022', assetsInlineLimit: 0 },
})
