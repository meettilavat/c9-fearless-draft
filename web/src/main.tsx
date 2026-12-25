import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/atkinson-hyperlegible-next'
import './styles/base.css'
import './styles/parts.css'
import './styles/pages.css'
import './styles/draft.css'
import './styles/evidence.css'
import './styles/share.css'
import './styles/disabled.css'
import './styles/follow.css'
import './styles/print.css'
import './styles/practice.css'
import './styles/league.css'
import { App } from './App'
import { Broken } from './parts/Broken'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Broken><App /></Broken>
  </StrictMode>,
)
