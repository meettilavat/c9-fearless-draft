import type { ReactNode } from 'react'
import { day, gameRange, pct, roleName } from '../lib/format'
import { easiest, ranked, useLeague, type Board, type Exposure, type Rival } from '../lib/league'
import { useApp } from '../lib/series'
import { vars } from '../lib/style'
import { Fresh, Stroke } from '../parts/controls'
import { Magnet } from '../parts/Magnet'

const list = (names: string[]) => new Intl.ListFormat('en-US').format(names)

/** Every opponent in our league on one board: where each team breaks, and where we do. */
export function League() {
  const { us, them, series } = useApp()
  const { board, error } = useLeague()
  const single = series.bestOf === 1
  const first = board?.teams.every(({ id }) => board.rows[id]) ? easiest(board).map((t) => t.player) : []
  const verb = single ? (first.length > 1 ? 'are' : 'is') : first.length > 1 ? 'run' : 'runs'
  if (board && !board.teams.length)
    return (
      <>
        <h1>{us.name} has no league to look at</h1>
        <p className="lead">
          {board.season ? `They aren’t one of the teams reported for ${board.season}.` : 'The data has no recent games of theirs in a league.'} Choose
          another team at the top, or read the <a href="#/scout/report">scouting report on {them.name}</a>.
        </p>
      </>
    )
  return (
    <>
      <header className="league-head">
        <h1 aria-live="polite">
          {first.length
            ? `${list(first)} ${verb} ${single ? 'the easiest to push off their champions' : 'out of champions first'}`
            : single ? 'Who is the easiest to push off their champions?' : 'Who runs out of champions first?'}
        </h1>
        <button type="button" onClick={() => window.print()} disabled={!board?.ours}>Print</button>
        <p className="lead">
          {board && `Every other team in the ${board.league}: whom we’d go after, and which of their champions to take${single ? '' : ', one per game'}. `}
          Off comfort means on a champion that player has picked fewer than three times on stage.
        </p>
      </header>
      <Fresh query={{ loading: !error && !board?.ours, error }}>
        {board && <Teams board={board} first={first} stopped={!!error} />}
      </Fresh>
    </>
  )
}

function Teams({ board, first, stopped }: { board: Board; first: string[]; stopped: boolean }) {
  const { us, series } = useApp()
  const teams = ranked(board)
  const [any] = Object.values(board.rows)
  // One answer comes in at a time. The place it will go to says so.
  const next = teams.find(({ id }) => !board.rows[id])?.id
  const working = !stopped && 'Working it out'
  const we = board.ours?.players[0]
  const others = board.ours?.opponents
  const lines = teams.map(({ id, name }) => {
    const row = board.rows[id]
    const target = row?.targets[0]
    return (
      <Line key={id} team={{ id, name }} who={target} first={!!target && first.includes(target.player)} note={id === next ? working : row && 'Nobody we know enough about'}>
        {row?.take.map((c) => <Magnet key={c} name={c} size={44} />)}
        {row && <span className="paper">{list(row.take)}</span>}
        {target && !row.take.length && <small>None of ours can play their champions</small>}
      </Line>
    )
  })
  const above = we ? teams.filter(({ id }) => (board.rows[id].targets[0]?.lean ?? -1) >= we.lean).length : lines.length
  lines.splice(above, 0, (
    <Line key={us.id} team={us} who={we} ours note={board.ours ? 'Nobody we know enough about' : next === undefined && working}>
      {we && <small>{we.named === others ? `All ${others} others` : `${we.named} of the ${others} others`} would go after them. <a href="#/practice">What to practice</a></small>}
    </Line>
  ))
  return (
    <>
      <table className="league" style={vars({ rows: lines.length })}>
        <thead>
          <tr>
            <th scope="col">Team</th>
            <th scope="col">Whom to go after</th>
            <th scope="col">Off comfort in {any ? gameRange(any.late) : 'late games'}<small aria-hidden="true"><i className="tick" />if we draft normally</small></th>
            <th scope="col">{series.bestOf === 1 ? 'Take one of these' : 'Take, one per game'}</th>
          </tr>
        </thead>
        <tbody>{lines}</tbody>
      </table>
      <Fine board={board} />
    </>
  )
}

function Line({ team, who, first, ours, note, children }: { team: Rival; who?: Exposure; first?: boolean; ours?: boolean; note: ReactNode; children: ReactNode }) {
  const { us, dispatch } = useApp()
  const choose = () => {
    if (!ours) dispatch({ type: 'teams', us: us.id, them: team.id })
  }
  const [after, normally] = who ? [`${pct(who.lean)} if ${ours ? 'they' : 'we'} go after ${who.player}`, `${pct(who.normal)} if ${ours ? 'they' : 'we'} draft normally`] : []
  return (
    <tr data-first={first || undefined} data-ours={ours || undefined}>
      <th scope="row">{ours ? <>{team.name}<small>That’s us</small></> : <a href="#/scout/report" onClick={choose}>{team.name}</a>}</th>
      <td>{who ? <><a className="who" href={ours ? '#/practice' : '#/plan'} onClick={choose}>{who.player}</a> <small>{roleName[who.role]}</small></> : <small>{note}</small>}</td>
      <td>{who && <><Stroke value={who.lean} mark={who.normal} tip={`${after}\n${normally}`} /><span className="sr">{normally}</span></>}</td>
      <td>{children}</td>
    </tr>
  )
}

function Fine({ board }: { board: Board }) {
  const { meta, series } = useApp()
  const [any] = Object.values(board.rows)
  const unknown = board.teams.flatMap(({ id, name }) => board.rows[id]?.unknown.map((p) => `${p.player ?? 'the new player'} (${name})`) ?? [])
  return (
    <p className="hint">
      <span className="screen">Click a player for the plan against that team, or a team for its scouting report. </span>
      {any && `Simulated: we take one of that player’s champions ${series.bestOf === 1 ? 'and ban another' : `in every game and ban one from game ${any.late[0]} on`}. Otherwise both teams draft the way they have on stage. `}
      A point or two is noise, and none of this says who wins.{' '}
      {board.season ? `Line-ups are the ones reported for ${board.season}. ` : `Line-ups are from each team’s last match in the data, up to ${day(meta.data.to)}, so later moves are missing. `}
      {unknown.length > 0 && `Not counted, because we haven’t seen enough of them in their role: ${list(unknown)}.`}
    </p>
  )
}
