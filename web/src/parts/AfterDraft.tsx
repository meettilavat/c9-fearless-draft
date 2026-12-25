import { useEffect, useRef } from 'react'
import { ROLES, useQuery, type PoolRow, type Role } from '../lib/api'
import { gameRange, pct, plural, roleName } from '../lib/format'
import { useReview, type Seat } from '../lib/lookahead'
import { lockedBefore, planRequest, playedGames, useApp, type Aim } from '../lib/series'
import { and } from '../lib/share'
import { Magnet } from './Magnet'

/** The search field is gone when a draft ends, so the keyboard goes on from what comes next. */
function useNextButton() {
  const button = useRef<HTMLButtonElement>(null)
  useEffect(() => button.current?.focus({ preventScroll: true }), [])
  return button
}

/** After a draft: what it did to the player we go after, and what it cost us. */
export function Done({ aim, n, target, next, onNext, onRest, onStop }: {
  aim: Aim | null
  n: number
  target?: PoolRow
  next: string
  onNext?: () => void // none after the last game
  onRest?: () => void // the app plays the rest of a rehearsal for us
  onStop?: () => void // it's doing that
}) {
  const { meta, series, edits } = useApp()
  const { review, error } = useReview(aim, n)
  useQuery(onNext && n === playedGames(series) ? '/api/plan' : null, planRequest(meta, series, edits)) // while this is read, for the next draft
  const button = useNextButton()
  const picked = new Set([...lockedBefore(meta, series, n + 1), ...(edits.disabled ?? [])]) // bans are over, picks stay gone
  const t = review?.target, took = t && and(t.took)
  const ours = review?.games[n - 1].us ?? []
  const price = ours.filter((s) => s.off)
  return (
    <>
      <h2>Game {n} is in</h2>
      <div className="review" aria-busy={!review && !error}>
        {error && <p className="problem" role="alert">{error}</p>}
        {t && t.off !== null && (
          <p className="big">
            <b>{pct(t.off)}</b> of {gameRange(review.late.filter((g) => g > n))} off comfort for {target?.player}
            {!took ? '. We took none of their champions in this game.'
              : t.clear ? `, instead of ${pct(t.without!)} if we had left them ${took}.`
              : `. Taking ${took} made no difference we can measure.`}
          </p>
        )}
        {t && target && (
          <>
            <div className="pool">{target.champions.map((c, i) => <Magnet key={c.champion} name={c.champion} gone={picked.has(c.champion)} order={i / 4} />)}</div>
            <p>{t.left} of their {t.of} comfort champions left.</p>
          </>
        )}
        {ours.some((s) => s.off !== null) && (
          <p>
            {price.length ? `On our side, ${and(price.map((s) => `${s.player} on ${s.champion}`))} ${price.length === 1 ? 'was' : 'were'} off comfort.` : 'It cost us nothing: nobody of ours was off comfort.'}
            {ours.some((s) => s.off === null) && ' That’s for the players whose pools we know.'}
          </p>
        )}
      </div>
      {onStop ? <button type="button" onClick={onStop}>Stop here</button> : onNext && <button ref={button} type="button" className="main" onClick={onNext}>{next}</button>}
      {onRest && <button type="button" className="plain" onClick={onRest}>Play the other games for us</button>}
      <p><a href="#/plan">See the updated plan</a></p>
    </>
  )
}

const times = (n: number) => ['', 'once', 'twice'][n] || `${n} times`

/** After the last game: how often each of their players really ended up off comfort. */
export function Final({ aim, n, alone, onAgain }: { aim: Aim | null; n: number; alone: boolean; onAgain: () => void }) {
  const { them } = useApp()
  const { review, error } = useReview(aim, n)
  const button = useNextButton()
  const { games = [], late = [], usual } = review ?? {}
  const seat = (g: number, role: Role): Seat | undefined => games[g - 1]?.them.find((s) => s.role === role)
  const hits = (role: Role) => late.filter((g) => seat(g, role)?.off).length
  const those = late.length > 1 ? `the last ${late.length} games` : 'this game'
  const name = aim && seat(1, aim.role)?.player
  const expected = aim && usual?.them[ROLES.indexOf(aim.role)]
  const ours = late.flatMap((g) => games[g - 1].us).filter((s) => s.off !== null)
  const off = ours.filter((s) => s.off).length
  return (
    <section className="final" aria-busy={!review && !error}>
      <h2>
        {!name || !aim ? 'That was the last game'
          : late.length === 1 ? `${name} ${hits(aim.role) ? 'was off comfort' : 'got a comfort champion'}`
          : !hits(aim.role) ? `${name} was never off comfort in ${those}`
          : `${name} was off comfort in ${hits(aim.role) === late.length ? 'each' : hits(aim.role)} of ${those}`}
      </h2>
      {error && <p className="problem" role="alert">{error}</p>}
      {review && (
        <>
          <p className="lead">
            {name && expected != null && `If we draft as usual, that happens in ${pct(expected)} of ${late.length > 1 ? 'them' : 'series'}. `}
            {ours.length > 0 && `Our own players were ${off ? `off comfort ${times(off)}` : 'never off comfort'}${usual?.us == null ? '' : `. As usual, it’s about ${plural(Math.round(usual.us * ours.length), 'time')}`}.`}
          </p>
          <button ref={button} type="button" className="main" onClick={onAgain}>{alone ? 'Rehearse it again' : 'Start a new series'}</button>
          <table className="numbers ran-out">
            <thead><tr><th scope="col">{them.name}</th>{games.map((_, i) => <th key={i} scope="col"><span>Game </span>{i + 1}</th>)}<th scope="col">{late.length > 1 ? `Last ${late.length} games` : 'Off comfort'}</th></tr></thead>
            <tbody>
              {ROLES.map((role) => (
                <tr key={role} data-target={role === aim?.role || undefined}>
                  <th scope="row"><b>{seat(1, role)?.player}</b><small>{roleName[role]}</small></th>
                  {games.map((_, i) => {
                    const s = seat(i + 1, role)
                    return <td key={i}>{s?.champion && <><Magnet name={s.champion} size={40} tip="" /><span><span>{s.champion}</span>{s.off && <em>off<span> comfort</span></em>}</span></>}</td>
                  })}
                  <td>{late.some((g) => seat(g, role)?.off === null) ? <small>Pool unknown</small> : <b>{hits(role)} of {late.length}</b>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  )
}
