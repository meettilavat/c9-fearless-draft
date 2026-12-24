/** The demo that runs entirely in the browser. The app is the same one, started by ../main.tsx. */
import './connect' // first: from here on the app's requests go to the worker
import '../main'
import { createRoot } from 'react-dom/client'
import './demo.css'
import { EngineStatus } from './EngineStatus'

const ledge = document.body.appendChild(document.createElement('div'))
ledge.className = 'engine'
createRoot(ledge).render(<EngineStatus />)
