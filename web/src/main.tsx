import { StrictMode, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import './styles/tokens.css'
import './styles.css'
import './styles/screens.css'
import './styles/concept.css'
import './styles/visage.css'
import './styles/revue.css'
import { post } from './api'
import { refresh, setRuns, stop, useRuns, type Active } from './runs'
import { introDue, isFirstVisit } from './intro'
import { Khatam, Loading } from './ui'
import Concept from './screens/Concept'
import Home from './screens/Home'
import Choix from './screens/Choix'
import Programme from './screens/Programme'
import Goal from './screens/Goal'
import Identity from './screens/Identity'
import Dossier from './screens/Dossier'
import Send from './screens/Send'
import Tracker from './screens/Tracker'

function TopBar() {
  const sending = useLocation().pathname === '/envoi'
  return (
    <header className="topbar">
      <a className="skip" href="#contenu">Aller au contenu</a>
      <NavLink className="mark" to="/"><Khatam />FundPilot</NavLink>
      <nav aria-label="Navigation principale">
        <NavLink to="/" end>Accueil</NavLink>
        <NavLink to="/programme">Programme</NavLink>
        <NavLink to="/objectif">Objectif</NavLink>
        <NavLink to="/identite">Identité</NavLink>
        <NavLink to="/dossier" className={({ isActive }) => (isActive || sending ? 'active' : '')}>Dossier et envoi</NavLink>
        <NavLink to="/suivi">Suivi</NavLink>
      </nav>
      <NavLink className="about" to="/concept">Comment ça marche</NavLink>
    </header>
  )
}

function Foot() {
  const concept = useLocation().pathname === '/concept'
  return (
    <footer className="foot">
      {concept && <p>Les exemples sont fictifs. Identités synthétiques uniquement sur la version hébergée.</p>}
      <Link to="/concept">Comment ça marche</Link>
    </footer>
  )
}

/** Pendant un dépôt, sur tous les écrans : arrêter l'agent tout de suite. Rien n'est demandé au serveur quand aucun agent ne tourne. */
function StopBar() {
  const runs = useRuns()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const bar = useRef<HTMLElement>(null)
  const on = runs.length > 0
  // la page garde libre, en bas, la hauteur réelle de la barre : elle change avec le nombre de dépôts et la largeur
  useLayoutEffect(() => {
    if (!on || !bar.current) return
    const page = document.documentElement
    const fit = () => page.style.setProperty('--barre', `${Math.ceil(bar.current?.getBoundingClientRect().height ?? 0)}px`)
    const watch = new ResizeObserver(fit)
    watch.observe(bar.current, { box: 'border-box' })
    fit()
    return () => { watch.disconnect(); page.style.removeProperty('--barre') }
  }, [on])
  useEffect(() => {
    if (!on) return
    const t = window.setInterval(() => void refresh().catch(() => {}), 2000)
    return () => clearInterval(t)
  }, [on])
  if (!on) return null
  const halt = (r: Active) => { setBusy(r.id); setError(''); stop(r.id).catch((e: Error) => setError(e.message)).finally(() => setBusy('')) }
  return (
    <aside ref={bar} className="stopbar" aria-label="Agent de dépôt en cours">
      {runs.map((r) => (
        <p key={r.id}><span>{r.relecture ? <><b>À relire, rien n’est encore envoyé</b> : </> : 'L’agent travaille sur votre dépôt : '}{r.name}</span>
          <button className="stop" disabled={busy === r.id} aria-label={`Arrêter l’agent : ${r.name}`} onClick={() => halt(r)}>{busy === r.id ? 'Arrêt…' : 'Arrêter'}</button></p>
      ))}
      {error && <p role="alert">{error}</p>}
    </aside>
  )
}

let opened: Promise<unknown> | null = null // un seul appel par chargement de la page
const open = () => (opened ??= post<{ runs?: Active[] }>('/session/open').then((v) => setRuns(v.runs ?? [])).catch((e) => { opened = null; throw e }))

/** Rien ne s'affiche avant que le serveur ait oublié pièces, photos et réponses sensibles du chargement précédent. */
function Gate({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const start = () => { setError(''); open().then(() => setReady(true), (e: Error) => setError(e.message)) }
  useEffect(start, [])
  return ready ? children : <Loading error={error} retry={start} />
}

/** « / » : l'accueil, sauf à la toute première visite. */
function Entry() {
  const [asking, setAsking] = useState(introDue)
  const go = useNavigate()
  useEffect(() => {
    if (!asking) return
    let on = true
    void isFirstVisit().then((first) => { if (on) { if (first) go('/concept', { replace: true }); else setAsking(false) } })
    return () => { on = false }
  }, [asking, go])
  return asking ? <Loading error="" retry={() => {}} /> : <Home />
}

function Screens() {
  return (
    <Routes>
      <Route path="/" element={<Entry />} />
      <Route path="/programme" element={<Choix />} />
      <Route path="/programme/piste" element={<Programme />} />
      <Route path="/objectif" element={<Goal />} />
      <Route path="/identite" element={<Identity />} />
      <Route path="/dossier" element={<Dossier />} />
      <Route path="/envoi" element={<Send />} />
      <Route path="/suivi" element={<Tracker />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <TopBar />
      <Routes>
        {/* hors de Gate : ouvrir cette page dans un nouvel onglet ne doit pas effacer les photos en cours dans l'autre */}
        <Route path="/concept" element={<Concept />} />
        <Route path="*" element={<Gate><Screens /></Gate>} />
      </Routes>
      <Foot />
      <StopBar />
    </BrowserRouter>
  </StrictMode>,
)
