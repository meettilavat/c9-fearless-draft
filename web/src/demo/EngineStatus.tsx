import { useEffect, useState, useSyncExternalStore } from 'react'
import { kit } from 'virtual:demo'
import { pct } from '../lib/format'
import { vars } from '../lib/style'
import { currentStatus, onStatus } from './connect'

/** On the ledge at the bottom of the window: how far the simulator is, until it runs. */
export function EngineStatus() {
  const { stage, loaded, asked } = useSyncExternalStore(onStatus, currentStatus)
  const [done, setDone] = useState(false)
  useEffect(() => {
    if (stage !== 'ready') return
    const timer = setTimeout(() => setDone(true), 8000)
    return () => clearTimeout(timer)
  }, [stage])

  if (done) return null
  if (stage === 'offline')
    return <p role="alert"><b>The simulator didn’t download completely.</b> Check your connection, then reload the page. What has arrived is kept.</p>
  if (stage === 'stopped') return <p role="alert"><b>The simulator stopped working.</b> Reload the page to start it again. Your series is saved.</p>
  if (stage === 'failed')
    return (
      <p role="alert">
        <b>The simulator can’t run in this browser.</b> Reload the page to try again, or use a current version of Chrome, Edge, Firefox or Safari. The
        same demo also runs on your own computer: <code>uv run fearless demo</code>
      </p>
    )
  const share = Math.min(1, loaded / kit.bytes)
  return (
    <>
      <i className="engine-line" data-stage={stage} style={vars({ v: share })} />
      <p role="status">
        {stage === 'ready' ? (
          <><b>The simulator is running in your browser.</b> Change anything you like. Nothing you enter leaves this device.</>
        ) : (
          <>
            {stage === 'start'
              ? <b>Starting the simulator in your browser.</b>
              : <b>Downloading the simulator to your browser<span aria-hidden="true">, {pct(share)}</span>.</b>}{' '}
            {asked ? 'Your answer comes as soon as it runs.' : 'You can read this page already. Changes are simulated as soon as it runs.'}
          </>
        )}
      </p>
    </>
  )
}
