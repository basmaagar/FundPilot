import { StrictMode, useEffect, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import './styles/tokens.css'
import './styles.css'
import './styles/screens.css'
import './styles/concept.css'
import { post } from './api'
import { Khatam, Loading } from './ui'
import Concept from './screens/Concept'
import Home from './screens/Home'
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
    </header>
  )
}

let opened: Promise<unknown> | null = null // un seul appel par chargement de la page
const open = () => (opened ??= post('/session/open').catch((e) => { opened = null; throw e }))

/** Rien ne s'affiche avant que le serveur ait oublié pièces, photos et réponses sensibles du chargement précédent. */
function Gate({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const start = () => { setError(''); open().then(() => setReady(true), (e: Error) => setError(e.message)) }
  useEffect(start, [])
  return ready ? children : <Loading error={error} retry={start} />
}

function Screens() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/programme" element={<Programme />} />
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
    </BrowserRouter>
  </StrictMode>,
)
