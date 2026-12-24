import { useMemo, useState } from 'react'
import { ROLES, useQuery, type Rate, type Report, type ScoutPlayer } from '../lib/api'
import { day, macroValue, pct, plural, roleName } from '../lib/format'
import { useApp } from '../lib/series'
import { Choice, Fresh, Stroke } from '../parts/controls'
import { Magnet } from '../parts/Magnet'

/** The opponent on one page: what stands out first, then the evidence. */
export function Scout() {
  const { them, edits } = useApp()
  const [last, setLast] = useState<number | null>(null)
  const body = useMemo(() => ({ team: them.id, last, edits }), [them.id, last, edits])
  const query = useQuery<Report>('/api/scout', body)
  const rep = query.data
  return (
    <Fresh query={query}>
      {rep && (
        <>
          <header className="scout-head">
            <div>
              <h1>{rep.team.name}</h1>
              <p className="lead"><Summary rep={rep} /></p>
            </div>
            <div className="scout-tools">
              {rep.games > 0 && <Choice<number | null> label="Games" value={last} options={[[null, 'All season'], [20, 'Last 20'], [10, 'Last 10']]} onChange={setLast} />}
              <button type="button" className="main" onClick={() => window.print()}>Print</button>
            </div>
          </header>
          <Standouts key={rep.team.id} rep={rep} />
          <Players rep={rep} />
          {rep.draft && <Habits draft={rep.draft} />}
          {rep.by_game && <Series rep={rep} />}
          {rep.macro.length > 0 && <Map rep={rep} />}
        </>
      )}
    </Fresh>
  )
}

function Summary({ rep }: { rep: Report }) {
  const { roster, record, window: w } = rep
  return (
    <>
      {record && w ? `${plural(record.wins, 'win')} and ${plural(record.losses, 'loss', 'losses')} from ${day(w.from, false)} to ${day(w.to)}. ` : 'A new team, so there are no games to report on yet. '}
      {roster && (
        <>
          {rep.games > 0 && `${['None', 'One', 'Two', 'Three', 'Four', 'All'][roster.returning]} of the five starters ${roster.returning === 1 ? 'returns' : 'return'} for ${roster.season}. `}
          The new line-up is <a href={roster.source} target="_blank" rel="noreferrer">{roster.status === 'announced' ? 'announced' : 'reported, not yet announced'}</a>, checked {day(roster.checked)}.
        </>
      )}
    </>
  )
}

function Standouts({ rep }: { rep: Report }) {
  const [all, setAll] = useState(false)
  const items = rep.standouts
  return (
    <section>
      <h2>What stands out</h2>
      {items.length ? (
        <ul className="standouts">
          {items.map((s, i) => <li key={s.text} data-more={(i > 2 && !all) || undefined}><b>{s.text}</b><p>{s.detail}</p></li>)}
        </ul>
      ) : <p className="empty">Nothing about this team differs clearly from the rest of the league.</p>}
      {items.length > 3 && <button type="button" className="plain" onClick={() => setAll(!all)}>{all ? 'Show the top three' : `Show ${items.length - 3} more`}</button>}
    </section>
  )
}

// ---- players -----------------------------------------------------------------------------------------

function Players({ rep }: { rep: Report }) {
  const { editPlayer } = useApp()
  return (
    <section>
      <h2>What each player can play</h2>
      <ul className="roster">
        {rep.players.map((p) => (
          <li key={p.role}>
            <div>
              <span>{roleName[p.role]}</span>
              <button type="button" className="name" onClick={() => editPlayer(rep.team.id, p.role)} data-tip="Edit what they can play">{p.player ?? 'Nobody yet'}</button>
              <small>{about(p, rep.team.name)}</small>
            </div>
            {p.champions.length ? (
              <div className="counts">
                {p.champions.map((c) => (
                  <Magnet key={c.champion} name={c.champion} size={40} count={c.games || undefined}
                    tip={`${c.champion}\n${c.games ? plural(c.games, 'stage game') : 'Added by you'}${c.wins ? `, ${c.wins} won` : ''}`} />
                ))}
                <Names rows={p.champions} />
              </div>
            ) : (
              <p className="empty">
                {p.role_swap ? `All ${p.stage_games} stage games in the data are at ${p.usual![0]}. ` : 'Fewer than three stage games on any champion. '}
                <button type="button" className="plain" onClick={() => editPlayer(rep.team.id, p.role)}>Add what they play</button>
              </p>
            )}
          </li>
        ))}
      </ul>
      <p className="hint">Champions with three or more stage games in the data, most used lately first. <span className="screen">Click a name to change the player or their pool.</span></p>
    </section>
  )
}

/** Paper has no tooltips, so the printed report spells the champions out. */
function Names({ rows }: { rows: { champion: string; games: number }[] }) {
  return <p className="paper">{rows.map((r) => (r.games ? `${r.champion}\u00a0${r.games}` : r.champion)).join(', ')}</p>
}

function about(p: ScoutPlayer, team: string) {
  if (!p.stage_games) return p.champions.length ? 'Pool entered by hand' : 'No stage games in the data'
  const games = plural(p.stage_games, 'stage game')
  return p.last_team && p.last_team !== team ? `${games}, last with ${p.last_team}` : games
}

// ---- drafts ------------------------------------------------------------------------------------------

function Habits({ draft }: { draft: NonNullable<Report['draft']> }) {
  return (
    <section>
      <h2>How they draft</h2>
      <div className="habits">
        <Ranking title="They pick" rows={draft.picks} />
        <Ranking title="They ban" rows={draft.bans} />
        <Ranking title="Opponents ban against them" rows={draft.banned_against} />
      </div>
      <div className="openings">
        <Opening title={`Their first pick, when they pick first (${plural(draft.opening.first.games, 'game')})`} rows={draft.opening.first.champions} />
        <Opening title={`Their first two, when they pick second (${plural(draft.opening.second.games, 'game')})`} rows={draft.opening.second.champions} />
        <div>
          <h3>Who gets their last pick</h3>
          <dl className="bars">
            {ROLES.map((r) => <div key={r}><dt>{roleName[r]}</dt><dd><Stroke value={draft.last_pick_roles[r]} /></dd></div>)}
          </dl>
        </div>
      </div>
    </section>
  )
}

function Ranking({ title, rows }: { title: string; rows: Rate[] }) {
  return (
    <div>
      <h3>{title}</h3>
      <ol className="ranking">
        {rows.slice(0, 6).map((r) => (
          <li key={r.champion}>
            <Magnet name={r.champion} size={34} tip="" />
            <span>{r.champion}</span>
            <Stroke value={r.rate} tip={`${plural(r.games, 'game')}\n${pct(r.rate)} of their drafts`} />
          </li>
        ))}
      </ol>
    </div>
  )
}

function Opening({ title, rows }: { title: string; rows: Rate[] }) {
  return (
    <div>
      <h3>{title}</h3>
      {rows.length
        ? <div className="counts">{rows.map((r) => <Magnet key={r.champion} name={r.champion} size={44} count={r.games} tip={`${r.champion}\n${plural(r.games, 'game')}, ${pct(r.rate)}`} />)}<Names rows={rows} /></div>
        : <p className="empty">Hasn’t happened in these games.</p>}
    </div>
  )
}

// ---- over a series ------------------------------------------------------------------------------------

function Series({ rep }: { rep: Report }) {
  const { team, league } = rep.by_game!
  const cell = (side: string, order: string) => rep.setups.find((s) => s.side === side && s.order === order)!
  return (
    <section className="split">
      <div>
        <h2>As a series goes on</h2>
        <p className="hint">Share of picks in each game. The black tick is the {rep.team.league} average.</p>
        <table className="by-game">
          <thead><tr><td />{team.map((r) => <th key={r.game} scope="col">Game {r.game}</th>)}</tr></thead>
          <tbody>
            {([['comfort', 'On a comfort champion'], ['new', 'First time on stage']] as const).map(([key, label]) => (
              <tr key={key}>
                <th scope="row">{label}</th>
                {team.map((r) => {
                  const mark = league.find((l) => l.game === r.game)?.[key]
                  return <td key={r.game}><Stroke value={r[key]} mark={mark} tip={`${pct(r[key])} of ${r.picks} picks\n${rep.team.league} average ${mark === undefined ? 'unknown' : pct(mark)}`} /></td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <h2>Side and pick order</h2>
        <p className="hint">Wins and losses. Small samples, so read them as habits, not as odds.</p>
        <table className="setups">
          <thead><tr><td /><th scope="col">Picking first</th><th scope="col">Picking second</th></tr></thead>
          <tbody>
            {(['blue', 'red'] as const).map((side) => (
              <tr key={side}>
                <th scope="row"><i className={`side ${side}`} />{side === 'blue' ? 'Blue side' : 'Red side'}</th>
                {(['first', 'second'] as const).map((order) => {
                  const s = cell(side, order)
                  return <td key={order}>{s.games ? `${s.wins}–${s.games - s.wins}` : 'None'}</td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Map({ rep }: { rep: Report }) {
  return (
    <section className="split">
      <div>
        <h2>On the map</h2>
        <p className="hint">Highlighted where the gap to the league is bigger than chance usually makes it.</p>
        <table className="macro">
          <thead><tr><td /><th scope="col">{rep.team.name}</th><th scope="col">{rep.team.league}</th></tr></thead>
          <tbody>
            {rep.macro.map((m) => (
              <tr key={m.key}>
                <th scope="row">{m.label}</th>
                <td><b data-far={Math.abs(m.z) >= 2 || undefined}>{macroValue(m.kind, m.value)}</b></td>
                <td>{m.kind === 'gold' ? 'Even' : macroValue(m.kind, m.league)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <h2>Their series</h2>
        <p className="hint screen">Open one to see every pick and ban next to what the model expected that morning.</p>
        <ul className="results">
          {rep.series.slice(0, 11).map((s) => (
            <li key={s.series_id}>
              <a href={`#/proof/${s.series_id}`}>
                <b>{s.won}–{s.lost}</b>
                <span>{s.opponent}</span>
                <small>{day(s.date)}</small>
              </a>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}
