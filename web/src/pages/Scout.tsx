import { useMemo, useState } from 'react'
import { ROLES, useQuery, type Habit, type Rate, type Report, type ScoutPlayer } from '../lib/api'
import { day, pct, plural, roleName } from '../lib/format'
import { useApp } from '../lib/series'
import { Choice, Fresh, Stroke } from '../parts/controls'
import { Magnet } from '../parts/Magnet'

/** One opponent. First what a coach can act on, then what each player can play and how they draft. */
export function Scout() {
  const { them, edits } = useApp()
  const [last, setLast] = useState<number | null>(null)
  const body = useMemo(() => ({ team: them.id, last, edits }), [them.id, last, edits])
  const query = useQuery<Report>('/api/scout', body)
  const rep = query.data
  return (
    <Fresh query={query}>
      <p className="back"><a href="#/scout">The whole league</a></p>
      {rep && (
        <>
          <header className="scout-head">
            <h1>{rep.team.name}</h1>
            <div className="scout-tools">
              {(last || rep.games > 20) && <Choice<number | null> label="Games" value={last} options={[[null, 'All season'], [20, 'Last 20']]} onChange={setLast} />}
              <button type="button" className="main" onClick={() => window.print()}>Print</button>
            </div>
          </header>
          <Standouts rep={rep} />
          <Players rep={rep} />
          {rep.draft && <Habits rep={rep} draft={rep.draft} />}
          {rep.by_game && <Series rep={rep} games={rep.by_game} />}
        </>
      )}
    </Fresh>
  )
}

/** That nothing sets a team apart is an answer too. */
function Standouts({ rep }: { rep: Report }) {
  return (
    <section>
      <h2>What stands out</h2>
      {rep.standouts.length > 0 && (
        <ul className="standouts">
          {rep.standouts.map((s) => <li key={s.text}><b>{s.text}</b><p>{s.detail}</p></li>)}
        </ul>
      )}
      {!rep.games ? <p>This is a new team, so there are no drafts to look at yet.</p>
        : !rep.standouts.some((s) => s.kind === 'draft') && (
          <p>{rep.standouts.length ? 'Nothing about their drafts does.' : 'Nothing does.'} They pick and ban like other teams at the same events, so there’s no habit to count on.</p>
        )}
    </section>
  )
}

// ---- players -----------------------------------------------------------------------------------------

function Players({ rep }: { rep: Report }) {
  const { edits, editPlayer } = useApp()
  const { roster } = rep
  return (
    <section>
      <h2>What each player can play</h2>
      <ul className="roster">
        {rep.players.map((p) => (
          <li key={p.role}>
            <div>
              <span>{roleName[p.role]}</span>
              <button type="button" className="name" onClick={() => editPlayer(rep.team.id, p.role)} data-tip="Edit what they can play">{p.player ?? 'Nobody yet'}</button>
              <small>{about(p)}</small>
            </div>
            {p.champions.length ? (
              <div className="counts">
                {p.champions.map((c) => (
                  <Magnet key={c.champion} name={c.champion} size={40} count={c.games || undefined} gone={edits.disabled?.includes(c.champion)}
                    tip={`${c.champion}\n${c.games ? plural(c.games, 'stage game') : 'Added by you'}${c.wins ? `, ${c.wins} won` : ''}${edits.disabled?.includes(c.champion) ? '\nDisabled' : ''}`} />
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
      <p className="hint">
        Champions with three or more stage games in the data, most used lately first. <span className="screen">Click a name to change the player or their pool. </span>
        {roster && <>The line-up for {roster.season} is <a href={roster.source} target="_blank" rel="noreferrer">{roster.status === 'announced' ? 'announced' : 'reported, not yet announced'}</a>, checked {day(roster.checked)}.</>}
      </p>
    </section>
  )
}

/** Paper has no tooltips, so the printed report spells the champions out. */
function Names({ rows }: { rows: { champion: string; games: number }[] }) {
  return <p className="paper">{rows.map((r) => (r.games ? `${r.champion}\u00a0${r.games}` : r.champion)).join(', ')}</p>
}

function about(p: ScoutPlayer) {
  if (!p.stage_games) return p.champions.length ? 'Pool entered by hand' : 'No stage games in the data'
  const games = plural(p.stage_games, 'stage game')
  return p.joined ? `${games}, last with ${p.last_team}` : games
}

// ---- drafts ------------------------------------------------------------------------------------------

function Habits({ rep, draft }: { rep: Report; draft: NonNullable<Report['draft']> }) {
  const { roster, window: w } = rep
  const { first, second } = draft.opening
  const [last, next] = [...ROLES].sort((a, b) => draft.last_pick_roles[b] - draft.last_pick_roles[a])
  const [bans, against] = [draft.bans.slice(0, 6), draft.banned_against.slice(0, 6)]
  return (
    <section>
      <h2>How they draft</h2>
      <p className="hint">
        From {plural(draft.games, 'draft')}{w && ` between ${day(w.from, false)} and ${day(w.to)}`}.{' '}
        {roster && `${['None', 'One', 'Two', 'Three', 'Four', 'All'][roster.returning]} of the five starters ${roster.returning === 1 ? 'returns' : 'return'} for ${roster.season}. `}
        The black tick is other teams at the same events.{[...bans, ...against].some((r) => r.unusual) && ' Yellow is clearly more than that.'}
      </p>
      <div className="habits">
        <Ranking title="They ban" rows={bans} />
        <Ranking title="Opponents ban against them" rows={against} />
        <div className="openings">
          <Opening title="Their first pick" when={`picking first, ${plural(first.games, 'game')}`} rows={first.champions} />
          <Opening title="Their first two" when={`picking second, ${plural(second.games, 'game')}`} rows={second.champions} />
          <div>
            <h3>Their last pick</h3>
            <p>Most often {roleName[last].toLowerCase()} ({pct(draft.last_pick_roles[last])}), then {roleName[next].toLowerCase()} ({pct(draft.last_pick_roles[next])})</p>
          </div>
        </div>
      </div>
    </section>
  )
}

function Ranking({ title, rows }: { title: string; rows: Habit[] }) {
  return (
    <div>
      <h3>{title}</h3>
      <ol className="ranking">
        {rows.map((r) => (
          <li key={r.champion} data-unusual={r.unusual || undefined}>
            <Magnet name={r.champion} size={34} tip="" />
            <span>{r.champion}</span>
            <Stroke value={r.rate} mark={r.others} tip={`${plural(r.games, 'game')}\n${pct(r.rate)} of their drafts, ${pct(r.others)} for other teams`} />
          </li>
        ))}
      </ol>
    </div>
  )
}

function Opening({ title, when, rows }: { title: string; when: string; rows: Rate[] }) {
  return (
    <div>
      <h3>{title} <small>{when}</small></h3>
      {rows.length
        ? <div className="counts">{rows.map((r) => <Magnet key={r.champion} name={r.champion} size={44} count={r.games} tip={`${r.champion}\n${plural(r.games, 'game')}, ${pct(r.rate)}`} />)}<Names rows={rows} /></div>
        : <p className="empty">Hasn’t happened in these games.</p>}
    </div>
  )
}

// ---- their series ------------------------------------------------------------------------------------

function Series({ rep, games }: { rep: Report; games: NonNullable<Report['by_game']> }) {
  return (
    <section className="split">
      <div>
        <h2>As a series goes on</h2>
        <p className="hint">How often their picks were off comfort, next to other teams at the same events.</p>
        <dl className="bars">
          {games.team.filter((r) => r.picks >= 15).map((r) => {
            const others = games.others.find((o) => o.game === r.game)!
            return (
              <div key={r.game} data-unusual={r.unusual || undefined}>
                <dt>Game {r.game}</dt>
                <dd><Stroke value={1 - r.comfort} mark={1 - others.comfort} tip={`${pct(1 - r.comfort)} of ${r.picks} picks\n${pct(1 - others.comfort)} for other teams`} /></dd>
              </div>
            )
          })}
        </dl>
      </div>
      <div>
        <h2>Their last series</h2>
        <p className="hint">
          {rep.record && `They won ${rep.record.wins} of ${plural(rep.games, 'game')}. `}
          <span className="screen">Open a series to see every pick and ban next to what the model expected that morning.</span>
        </p>
        <ul className="results">
          {rep.series.slice(0, 8).map((s) => (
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
