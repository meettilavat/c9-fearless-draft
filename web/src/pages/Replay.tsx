import { useState } from 'react'
import { ROLES, useQuery, type Replay as ReplayData, type ReplayGame, type Side } from '../lib/api'
import { day, eventName, pct, plural, roleName } from '../lib/format'
import { Fresh, Stroke } from '../parts/controls'
import { Lanes } from '../parts/Lanes'
import { Magnet } from '../parts/Magnet'

/** A real series next to what the app would have said that morning. */
export function Replay({ id }: { id: string }) {
  const query = useQuery<ReplayData>(`/api/series/${encodeURIComponent(id)}`)
  const r = query.data
  return (
    <>
      <p className="back"><a href="#/proof">All results</a></p>
      <h1>{r ? headline(r) : query.error ? 'That series isn’t in the data' : 'Loading the series'}</h1>
      <Fresh query={query}>
        {r && (
          <>
            <p className="lead">
              {eventName(r.event)}, {r.stage}, {day(r.date)}. Knowing only earlier days, the app had {r.top5} of the {r.actions} picks and bans among its
              five best guesses, and {r.top1} as its first.
            </p>
            <p className="hint">Highlighted champions were in its top five. Click a step to see what it expected there.</p>
            {r.games.map((g) => <Game key={g.number} game={g} />)}
          </>
        )}
      </Fresh>
    </>
  )
}

function headline({ teams: [a, b], score: [x, y] }: ReplayData) {
  if (x === y) return `${a} and ${b} drew ${x}–${y}`
  return x > y ? `${a} beat ${b} ${x}–${y}` : `${b} beat ${a} ${y}–${x}`
}

function Game({ game: g }: { game: ReplayGame }) {
  const [step, setStep] = useState(0)
  const s = g.steps[step]
  const names: Record<Side, string> = { blue: g.blue, red: g.red }
  return (
    <section className="replay-game">
      <h2>Game {g.number}: {names[g.winner]} won in {g.minutes} minutes</h2>
      <Lanes names={names} current={step} onSelect={setStep}
        steps={g.steps.map((x) => ({ ...x, planned: x.rank !== null && x.rank <= 5, tip: `${x.champion}\n${ranked(x.rank)}` }))} />
      <div className="replay-body">
        <div>
          <h3>{names[s.side]} {s.action === 'pick' ? 'picked' : 'banned'} {s.champion}</h3>
          <p>{ranked(s.rank)}. Its five best guesses:</p>
          <ol className="ranking">
            {s.top.map((t) => (
              <li key={t.champion}>
                <Magnet name={t.champion} size={34} planned={t.champion === s.champion} tip="" />
                <span>{t.champion}</span>
                <Stroke value={t.probability} />
              </li>
            ))}
          </ol>
        </div>
        <table className="numbers who-played">
          <caption>Who ended up off comfort</caption>
          <thead><tr><td />{(['blue', 'red'] as const).map((side) => <th key={side} scope="col"><i className={`side ${side}`} />{names[side]}</th>)}</tr></thead>
          <tbody>
            {ROLES.map((role) => (
              <tr key={role}>
                <th scope="row">{roleName[role]}</th>
                {(['blue', 'red'] as const).map((side) => {
                  const p = g.played.find((x) => x.side === side && x.role === role)
                  return (
                    <td key={side}>
                      {p && (
                        <span className="picked">
                          <Magnet name={p.champion} size={36} tip={`${p.champion}\n${p.player} had ${plural(p.games_before, 'stage game')} on it`} />
                          <span>
                            <b data-far={p.off || undefined}>{p.player}</b>
                            <small>{p.off ? 'off comfort' : 'on comfort'}{p.said !== null && <span>forecast {pct(p.said)}</span>}</small>
                          </span>
                        </span>
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

const ranked = (rank: number | null) => (rank === null ? 'New to the data that day, so not on its list' : rank === 1 ? 'The app’s first guess' : `Number ${rank} on the app’s list`)
