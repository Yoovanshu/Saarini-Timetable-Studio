/**
 * The web app's entry point: mounts <App /> into the page (index.html) in React strict mode.
 * Depends on: App.tsx, index.css (which pulls in the design tokens).
 */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
