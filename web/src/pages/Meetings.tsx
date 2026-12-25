import { useState } from 'react'
import { useQuery } from '../lib/api'
import type { Meeting, PastGame, PastMeetings, PastPlayer } from '../lib/evidence'
import { day, eventName, gameRange, pct, plural, roleName } from '../lib/format'
import { useApp } from '../lib/series'
import { and } from '../lib/share'
import { Choice, Fresh } from '../parts/controls'
import { Magnet } from '../parts/Magnet'

/** Every past series against this opponent, next to what the plan would have said that morning. */
export function Meetings() {
  const { us, them, meta } = useApp()
  const [season, setSeason] = useState<number | null>(null)
  const query = useQuery<PastMeetings>(`/api/meetings?us=${encodeURIComponent(us.id)}&them=${encodeURIComponent(them.id)}${season ? `&season=${season}` : ''}`)
  const d = query.data
  return (
    <>
      <p className="back"><a href="#/proof">All results</a></p>
      <h1>What would the plan have said?</h1>
      <Fresh query={query}>
        {!d && query.loading && (
          <p className="lead">Making the plan again for every series between {us.name} and {them.name}. This can take a few seconds.</p>
        )}
        {d && !d.meetings.length && (
          <p className="lead">{d.us} and {d.them} have never met in a best of 3 or 5 in this data. Pick another opponent to look back on.</p>
        )}
        {d && d.meetings.length > 0 && (
          <>
            <p className="lead">
              {d.us} played {plural(d.meetings.length, 'series', 'series')} against {d.them} in {d.season}. For each one the app made a plan from the
              games before that day. This is who it would have gone after, and what happened.
              {meta.data.demo && ' These matches are made up, so here it only shows how the page works.'}
            </p>
            <Verdict d={d} />
            <Table d={d} onSeason={setSeason} />
          </>
        )}
      </Fresh>
    </>
  )
}

const named = (m: Meeting) => m.players.find((p) => p.role === m.call)

function Verdict({ d }: { d: PastMeetings }) {
  const s = d.summary
  const calls = d.meetings.map((m) => named(m)?.player).filter((p) => p != null)
  const [most, ...rest] = [...new Set(calls)].map((p) => ({ player: p, times: calls.filter((x) => x === p).length })).sort((a, b) => b.times - a.times)
  if (!s || !most) return null
  return (
    <ul className="standouts verdict">
      <li>
        <b>It would have gone after {most.player} {rest.length ? `in ${most.times} of ${plural(calls.length, 'series', 'series')}` : calls.length > 1 ? 'every time' : ''}</b>
        {rest.length > 0 && <p>Otherwise {and(rest.map((r) => `${r.player} (${r.times})`))}.</p>}
      </li>
      {s.named.said !== null && (
        <li>
          <b>The player it named was off comfort in {s.named.off} of {plural(s.named.of, 'late game')}</b>
          <p>The plan expected about {Math.round(s.named.said * s.named.of)}. For their other four players it was {s.others.off} of {s.others.of}.</p>
        </li>
      )}
      <li>
        <b>{d.us} took {s.took.toFixed(1)} of that player’s champions per series</b>
        <p>Drafting as usual takes about {s.took_normal.toFixed(1)}. Leaning in takes about {s.took_lean.toFixed(1)}.</p>
      </li>
    </ul>
  )
}

function Table({ d, onSeason }: { d: PastMeetings; onSeason: (season: number) => void }) {
  const [everyone, setEveryone] = useState(false)
  const games = Array.from({ length: Math.max(...d.meetings.map((m) => m.players[0].games.length)) }, (_, i) => i + 1)
  return (
    <section>
      <header className="past-head">
        <h2>Series by series</h2>
        <Choice<boolean> label="Players shown" hideLabel value={everyone} options={[[false, 'The player it named'], [true, 'All five players']]} onChange={setEveryone} />
        {d.seasons.length > 1 && <Choice<number> label="Season" hideLabel value={d.season!} options={d.seasons.map((y) => [y, String(y)])} onChange={onSeason} />}
      </header>
      <p className="hint">Crossed out: that player’s champions that {d.us} took in that game. Highlighted: games they played off comfort.</p>
      <table className="past">
        <thead>
          <tr><th scope="col">Series</th><th scope="col">Who to go after</th>{games.map((n) => <th key={n} scope="col">Game {n}</th>)}</tr>
        </thead>
        {d.meetings.map((m) => {
          const rows = everyone ? m.players : m.players.filter((p) => p.role === m.call)
          return (
            <tbody key={m.series_id}>
              {(rows.length ? rows : [null]).map((p, i) => (
                <tr key={p?.role ?? 'none'}>
                  {i === 0 && <th scope="rowgroup" rowSpan={rows.length || 1}><Result m={m} /></th>}
                  {p ? <PlayerCells p={p} m={m} games={games} /> : <td colSpan={games.length + 1}>No call. The app hadn’t seen enough of their players yet.</td>}
                </tr>
              ))}
            </tbody>
          )
        })}
      </table>
      <p className="hint">
        This is a look back, not a test: nobody drafted with the plan in hand, and a few series can’t show whether it works. The{' '}
        <a href="#/proof">results page</a> covers every series. Late games are games 2 and 3 in a best of 3, and games 3 to 5 in a best of 5. Single
        games are left out.
      </p>
    </section>
  )
}

function Result({ m: { series_id, date, event, stage, score: [us, them] } }: { m: Meeting }) {
  return (
    <a href={`#/proof/${series_id}`}>
      <b>{us === them ? 'Drew' : us > them ? 'Won' : 'Lost'} {us}–{them}</b>
      <small>{day(date)}</small>
      <small>{eventName(event)}, {stage}</small>
    </a>
  )
}

function PlayerCells({ p, m, games }: { p: PastPlayer; m: Meeting; games: number[] }) {
  const call = p.role === m.call
  const took = p.games.reduce((n, g) => n + g.took.length, 0)
  return (
    <>
      <th scope="row" data-call={call || undefined}>
        <b>{p.player ?? 'Unknown player'}</b> {roleName[p.role]}
        {p.normal !== null && (
          <small>
            Forecast for {gameRange(m.late)}: {pct(p.normal)} off comfort{call && p.lean !== null && `, ${pct(p.lean)} if we lean in`}
          </small>
        )}
        <small>We took {took}{call && p.took_normal !== undefined && `, about ${p.took_normal.toFixed(1)} is usual`}</small>
      </th>
      {games.map((n) => <td key={n} data-game={n} data-empty={!p.games[n - 1] || undefined}>{p.games[n - 1] && <Played g={p.games[n - 1]} player={p.player} />}</td>)}
    </>
  )
}

function Played({ g, player }: { g: PastGame; player: string | null }) {
  return (
    <>
      {g.champion && (
        <span className="picked">
          <Magnet name={g.champion} size={34} tip="" />
          <span>
            <b data-far={g.off || undefined}>{g.champion}</b>
            {g.off && <small>off comfort</small>}
            {g.off === null && <small>{player ?? 'They'} didn’t play</small>}
          </span>
        </span>
      )}
      {g.took.map((c, i) => (
        <span key={c} className="lost">
          <span aria-hidden="true"><Magnet name={c} size={26} gone order={i} tip="" /></span>
          <span><span className="sr">We took </span>{c}</span>
        </span>
      ))}
    </>
  )
}
