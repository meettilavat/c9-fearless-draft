import { useEffect, useRef, useState } from 'react'
import { plural } from '../lib/format'
import { replaced, useApp, type Plan } from '../lib/series'
import { and, openLink, samePlan } from '../lib/share'

/** What waits at the top of the page: a plan someone sent, a link that doesn't work, a paste or a cleared draft that can be undone. */
export function Strips({ link }: { link?: string }) {
  const { meta, series, edits, shelf, mine, offer, pasted, cleared, dispatch } = useApp()
  const [broken, setBroken] = useState('')
  const top = useRef<HTMLDivElement>(null)
  const teamName = (id: string) => meta.teams.find((t) => t.id === id)!.name
  const playerNames = (ids: string[]) =>
    ids.length > 4 ? plural(ids.length, 'player') : and(ids.map((id) => (id.startsWith('new:') ? id.slice(4) : (meta.players.find((p) => p.id === id)?.name ?? id))))

  const own = useRef({ series, edits })
  useEffect(() => {
    own.current = { series, edits }
  })
  useEffect(() => {
    if (link === undefined) return
    let live = true
    const done = (problem: string, plan?: Plan) => {
      if (!live) return
      setBroken(problem)
      if (plan && !samePlan(plan, own.current, meta)) dispatch({ type: 'offer', plan }) // there's nothing to ask about the coach's own link
      window.location.replace('#/plan') // the plan is in now, and a reload shouldn't ask again
    }
    openLink(link, meta).then((plan) => done('', plan), (e: Error) => done(e.message))
    return () => {
      live = false
    }
  }, [link, meta, dispatch])
  const waiting = !!offer
  useEffect(() => {
    if (!waiting) return
    top.current?.scrollIntoView({ block: 'center' })
    top.current?.focus({ preventScroll: true })
  }, [waiting])

  const say = (act: () => void) => () => {
    act()
    top.current?.focus({ preventScroll: true })
  }
  const lost = mine && replaced(mine, { series, shelf, edits })
  const losing = lost && [
    ...lost.plans.map((s) => `your own plan for ${teamName(s.us)} against ${teamName(s.them)}`),
    ...lost.lineups.map((t) => `your line-up for ${teamName(t)}`),
    ...(lost.pools.length ? [`your pools for ${playerNames(lost.pools)}`] : []),
  ]
  return (
    <div ref={top} className="strips" tabIndex={-1} role="status">
      {broken && (
        <div className="strip">
          <p><b>{broken}</b></p>
          <button type="button" onClick={say(() => setBroken(''))}>Close</button>
        </div>
      )}
      {offer && (
        <div className="strip">
          <p>
            <b>Open the plan for {teamName(offer.series.us)} against {teamName(offer.series.them)}?</b> {contents(offer)}{' '}
            {mine ? 'It takes the place of the plan you’re looking at now. Your own work stays set aside.' : 'Your own work is set aside, not overwritten.'}
          </p>
          <button type="button" className="main" onClick={say(() => { dispatch({ type: 'answer', open: true }); window.location.hash = '#/plan' })}>Open it</button>
          <button type="button" onClick={say(() => dispatch({ type: 'answer', open: false }))}>{mine ? 'Not now' : 'Keep mine'}</button>
        </div>
      )}
      {mine && !offer && (
        <div className="strip">
          <p><b>You’re looking at the plan you opened.</b> Your own work is set aside.{!!losing?.length && ` Keeping this one replaces ${and(losing)}.`}</p>
          <button type="button" className="main" onClick={say(() => dispatch({ type: 'mine', keep: false }))}>Go back to mine</button>
          <button type="button" onClick={say(() => dispatch({ type: 'mine', keep: true }))}>Keep this one</button>
        </div>
      )}
      {cleared && (
        <div className="strip" data-follow>
          <p><b>Cleared {cleared.what}.</b></p>
          <button type="button" onClick={say(() => dispatch({ type: 'cleared', undo: true }))}>Undo</button>
          <button type="button" onClick={say(() => dispatch({ type: 'cleared', undo: false }))}>Close</button>
        </div>
      )}
      {pasted && (
        <div className="strip" data-follow>
          <p><b>Changed the {Object.keys(pasted.changes).length === 1 ? 'pool' : 'pools'} of {playerNames(Object.keys(pasted.changes))}.</b></p>
          <button type="button" onClick={say(() => dispatch({ type: 'pasted', undo: true }))}>Undo</button>
          <button type="button" onClick={say(() => dispatch({ type: 'pasted', undo: false }))}>Close</button>
        </div>
      )}
    </div>
  )
}

/** "Best of 5, with 2 drafts, pools for 7 players and 1 disabled champion." */
function contents({ series, edits }: Plan) {
  const drafts = series.games.filter((g) => g.steps.length).length, pools = Object.keys(edits.pools).length, off = edits.disabled?.length ?? 0
  const parts = [drafts ? [plural(drafts, 'draft')] : [], pools ? [`pools for ${plural(pools, 'player')}`] : [], off ? [plural(off, 'disabled champion')] : []].flat()
  return `Best of ${series.bestOf}${parts.length ? `, with ${and(parts)}` : ''}.`
}
