import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import './styles.css'
import Home from './screens/Home'
import Programme from './screens/Programme'
import Goal from './screens/Goal'
import Identity from './screens/Identity'
import Dossier from './screens/Dossier'
import Send from './screens/Send'

function TopBar() {
  const sending = useLocation().pathname === '/envoi'
  return (
    <header className="topbar">
      <a className="skip" href="#contenu">Aller au contenu</a>
      <NavLink className="mark" to="/">FundPilot</NavLink>
      <nav aria-label="Navigation principale">
        <NavLink to="/" end>Accueil</NavLink>
        <NavLink to="/programme">Programme</NavLink>
        <NavLink to="/objectif">Objectif</NavLink>
        <NavLink to="/identite">Identité</NavLink>
        <NavLink to="/dossier" className={({ isActive }) => (isActive || sending ? 'active' : '')}>Dossier et envoi</NavLink>
      </nav>
    </header>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <TopBar />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/programme" element={<Programme />} />
        <Route path="/objectif" element={<Goal />} />
        <Route path="/identite" element={<Identity />} />
        <Route path="/dossier" element={<Dossier />} />
        <Route path="/envoi" element={<Send />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)
