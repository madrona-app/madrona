import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { initSentry } from './lib/sentry'
import { installErrorReporting } from './lib/errorLog'
import './index.css'
import './styles/flow.css'
import App from './App.tsx'

// Initialize Sentry before rendering (no-op if VITE_SENTRY_DSN is not set)
initSentry()

// Errors that escape React and every handler go to Madrona's own error log
// (lib/errorLog.ts). Sentry, when set up, catches them too, on its own.
installErrorReporting()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
