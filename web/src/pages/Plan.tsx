import { useMemo, useState } from 'react'
import { ROLES, useQuery, type Board, type Gain, type Kind, type PlanData, type Player, type Role, type Strength, type Target, type Who } from '../lib/api'
import { useLeftOut } from '../lib/champions'
import { gameRange, inWords, month, pct, plural, roleName, sentence } from '../lib/format'
import { aimOf, clashes, picksFirst, planRequest, playedGames, useApp, type Aim } from '../lib/series'
import { and, ifGone, nobodyCan } from '../lib/share'
import { vars } from '../lib/style'
import { ChampionPicker, Choice, Fresh, Stroke } from '../parts/controls'
import { Disabled } from '../parts/Disabled'
import { Drawbacks } from '../parts/Drawbacks'
import { Files } from '../parts/Files'
import { Magnet } from '../parts/Magnet'

export function Plan() {
  const { meta, series, edits, us, them, dispatch } = useApp()
  const played = playedGames(series)
  const over = played >= series.bestOf
  const body = useMemo(() => planRequest(meta, series, edits), [meta, series, edits])
  const query = useQuery<PlanData>(over ? null : '/api/plan', body)

  const plan = query.data
  if (over)
    return (
      <>
        <h1>That was the last game</h1>
        <p className="lead">All {plural(series.bestOf, 'draft')} of {us.name} against {them.name} {series.bestOf === 1 ? 'is' : 'are'} in. You can still look back at them under <a href="#/draft">Draft</a>.</p>
        <button type="button" className="main" onClick={() => dispatch({ type: 'restart' })}>Start a new series</button>
      </>
    )
  return (
    <>
      <div className="intro">
        <h1>{series.bestOf === 1 ? 'Who can we push off their champions?' : 'Who can we run out of champions?'}</h1>
        <p className="lead">
          {series.bestOf === 1
            ? 'Nobody runs out in a single game. Picks and bans can still keep a player off the champions they know best.'
            : 'In Fearless, every champion that gets picked is gone for the rest of the series. Keep picking from one player’s pool and they’re left with champions they’ve hardly played on stage.'}
        </p>
      </div>
      <Fresh query={query}>
        {plan ? <Loaded plan={plan} played={played} waiting={query.loading || !!query.error} /> : !query.error && <p className="empty">Simulating the series</p>}
      </Fresh>
    </>
  )
}

function Loaded({ plan, played, waiting }: { plan: PlanData; played: number; waiting: boolean }) {
  const { series, edits, us, them } = useApp()
  const target = aimOf(series, plan)
  const board = plan.boards[target ? `${target.role}:${target.strength}` : 'none']
  return (
    <>
      <h1 className="paper">{us.name} against {them.name}, best of {plan.best_of}</h1>
      {edits.disabled && <p className="paper">{nobodyCan(edits.disabled)}</p>}
      <div className="aim">
        <Targets plan={plan} aim={target} />
        <Call plan={plan} target={target && plan.targets.find((t) => t.role === target.role)!} strength={target?.strength ?? 'lean'} />
        <PickOrder plan={plan} next={played + 1} />
      </div>
      <Sheet plan={plan} board={board} target={target?.role ?? null} waiting={waiting} />
    </>
  )
}

// ---- who to go after -----------------------------------------------------------------------------------

function Targets({ plan, aim }: { plan: PlanData; aim: Aim | null }) {
  const { meta, dispatch, editPlayer } = useApp()
  const players = Object.fromEntries(plan.teams[1].players.map((p) => [p.role, p])) as Record<Role, Player>
  const unknown = plan.teams[1].players.filter((p) => !p.known)
  const late = gameRange(plan.late)
  return (
    <fieldset className="targets">
      <legend>How often each player is off their comfort champions in {late}</legend>
      <p className="hint">A comfort champion is one of their role that they’ve played in three or more stage games since {month(meta.data.from)}.</p>
      <div className="targets-head" aria-hidden="true">
        <span className="key"><i className="dot normal" />If we draft normally</span>
        <span className="key"><i className="dot lean" />If we lean in</span>
        <span className="key"><i className="dot commit" />If we go all in</span>
        <span className="scale"><i>0%</i><i>50%</i><i>100%</i></span>
      </div>
      {plan.targets.map((t) => {
        const name = players[t.role].player
        return (
          <label key={t.role} className="target">
            <input type="radio" name="target" checked={aim?.role === t.role}
              onChange={() => dispatch({ type: 'target', target: { role: t.role, strength: aim?.strength ?? 'lean' } })} />
            <span className="who"><b>{name}</b> {t.role}</span>
            <span className="track" style={vars({ a: t.normal, b: t.lean, c: t.commit })}>
              <i className="span" />
              <i className="dot normal" data-tip={`${pct(t.normal)}\nif we draft normally`} />
              <i className="dot lean" data-tip={`${pct(t.lean)}\nif we lean in`} />
              <i className="dot commit" data-tip={`${pct(t.commit)}\nif we go all in`} />
              <span className="from">{pct(t.normal)}</span>
              <span className="to">{pct(t.commit)}</span>
              <span className="sr">if we draft normally, {pct(t.lean)} if we lean in, {pct(t.commit)} if we go all in</span>
            </span>
          </label>
        )
      })}
      <label className="target">
        <input type="radio" name="target" checked={!aim} onChange={() => dispatch({ type: 'target', target: null })} />
        <span className="who"><b>Nobody</b></span>
        <span className="note">Draft normally</span>
      </label>
      {unknown.map((p) => (
        <p key={p.role} className="target unknown">
          <span className="who"><b>{p.player}</b> {p.role}</span>
          <span className="note">
            {p.role_swap ? `Has never played ${p.role} on stage in the data.` : 'Fewer than three stage games on any champion.'}{' '}
            <button type="button" className="plain" onClick={() => editPlayer(plan.teams[1].id, p.role)}>Add what they play</button>
          </span>
        </p>
      ))}
    </fieldset>
  )
}

function Call({ plan, target, strength }: { plan: PlanData; target: Target | null; strength: Strength }) {
  const { dispatch } = useApp()
  const name = target && plan.teams[1].players.find((p) => p.role === target.role)?.player
  if (!target)
    return (
      <section className="call">
        <h2>Draft normally</h2>
        <p>Choose a player to see which of their champions to take in which game, and when bans start to help.</p>
      </section>
    )
  return (
    <section className="call">
      <h2>Go after {name}</h2>
      <Choice<Strength> label="How hard" hideLabel value={strength} options={[['lean', 'Lean in'], ['commit', 'Go all in']]}
        onChange={(s) => dispatch({ type: 'target', target: { role: target.role, strength: s } })} />
      <p className="big">
        <b>{pct(target[strength])}</b> {plan.late.length === 1 ? 'of the time off their comfort champions in' : 'of'} {gameRange(plan.late)}
        {plan.late.length > 1 && ` off their comfort champions if it goes to game ${plan.best_of}`}, instead of {pct(target.normal)}.
      </p>
      <OnePerGame plan={plan} target={target} strength={strength} />
      <Drawbacks plan={plan} aim={{ role: target.role, strength }} />
    </section>
  )
}

/** What to do about it, the way it was simulated: one of the target's champions per game, and bans once the pool is thin. */
function OnePerGame({ plan, target, strength }: { plan: PlanData; target: Target; strength: Strength }) {
  const { take } = plan.boards[`${target.role}:${strength}`]
  const name = plan.teams[1].players.find((p) => p.role === target.role)?.player
  const theirs = Object.fromEntries(target.order.map((c) => [c.champion, c]))
  const rows = plan.games.flatMap((game, i) => take[i].map(([champion, there]) => ({ game, there, ...theirs[champion] })))
  const single = plan.games.length === 1, early = plan.late[0] !== plan.games[0]
  const bans = `${inWords(plan.bans[strength])} of our bans ${plan.bans[strength] === 1 ? 'goes' : 'go'} at them too`
  const who = [...new Set(rows.map((c) => c.player))]
  const stage = (c: (typeof rows)[number]) =>
    c.can === null ? `we don’t know yet what ${c.player ?? 'our player'} plays` : c.stage_games ? `${c.player} has ${plural(c.stage_games, 'stage game')} on it` : `${c.player} has it ready`
  const rusty = rows.filter((c) => !c.comfort)
  return (
    <>
      {rows.length > 0 ? (
        <div className="per-game">
          <h3>Take one of their champions{!single && ' per game'}</h3>
          <ol>
            {rows.map((c) => (
              <li key={c.champion}>
                <small>Game {c.game}</small>
                <Magnet name={c.champion} size={48} tip={`${c.champion}\nStill there before game ${c.game} in ${pct(c.there)} of the series\n${sentence(stage(c))}`} />
                <b>{c.champion}</b>
              </li>
            ))}
          </ol>
          <p>
            {ifGone(plan, { role: target.role, strength })} {rows.length > 1 ? 'They’re' : 'It’s'}{' '}
            {single ? `one of the champions ${name} is most likely to play` : `what ${name} falls back on late in the series`}
            {!rusty.length && who.length === 1 && `, and ${who[0]} is comfortable on ${rows.length > 1 ? 'all of them' : 'it'} too`}.
            {rusty.length > 0 && ` Check ${and(rusty.map((c) => c.champion))} first: ${and([...new Set(rusty.map(stage))])}.`}
          </p>
        </div>
      ) : (
        <p>
          {target.order.length ? `Our own plan leaves us none of ${name}’s champions to pick` : `None of our players has played one of ${name}’s champions on stage`}, so
          only bans can take them away.
        </p>
      )}
      <p>
        {sentence(single ? bans : early ? `from game ${plan.late[0]} on, ${bans}` : `in every game, ${bans}`)}.
        {early && ' Earlier it would do less: a banned champion is back in the next game.'}
      </p>
    </>
  )
}

function PickOrder({ plan, next }: { plan: PlanData; next: number }) {
  const { meta, series, dispatch } = useApp()
  const { games, blue_wins, first_wins } = meta.season
  const gains = plan.first_pick
  const more = (when: string, rows: Gain[]) => rows.length > 0 && `Picking ${when} gets us ${and(rows.map(([c]) => c))} more often. `
  return (
    <section className="order">
      <h3>Pick order in game {next}</h3>
      <Choice<boolean | null> label={`Pick order in game ${next}`} hideLabel value={picksFirst(series.games[next - 1])}
        options={[[null, 'Not decided'], [true, 'We pick first'], [false, 'They pick first']]}
        onChange={(usFirst) => dispatch({ type: 'setup', game: next, usFirst })} />
      {!gains ? (
        <p>The sheet below assumes this order, then alternates.</p>
      ) : (
        <>
          <p>{more('first', gains.gain_first)}{more('second', gains.gain_second)}</p>
          {games > 0 && (
            <p className="hint">
              Choose for the champions, not the odds: this season the team picking first won {pct(first_wins / games)} of {games.toLocaleString('en-US')} games, and
              blue side won {pct(blue_wins / games)}.
            </p>
          )}
        </>
      )}
      <Disabled />
    </section>
  )
}

// ---- the sheet: game by game ---------------------------------------------------------------------------

function Sheet({ plan, board, target, waiting }: { plan: PlanData; board: Board; target: Role | null; waiting: boolean }) {
  const { us, them, edits, pastePools } = useApp()
  const [side, setSide] = useState<Who>('them')
  const [all, setAll] = useState(false)
  const t = side === 'us' ? 0 : 1
  const team = plan.teams[t]
  const columns = Array.from({ length: plan.best_of }, (_, i) => i + 1)
  const start = plan.games[0]
  const name = side === 'them' && team.players.find((p) => p.role === target)?.player
  const ideas = (kind: Kind, g: number): Idea[] =>
    (kind === 'pick' ? board.take : board.ban)[g - start].map(([champion, share]) => ({
      champion,
      why: kind === 'pick'
        ? `${champion}\nStill there before game ${g} in ${pct(share)} of the series`
        : `${champion}\nWe ban it in ${pct(share)} of the simulated drafts`,
    }))
  return (
    <section className="sheet">
      <header>
        <h2>The plan, game by game</h2>
        <Choice<Who> label="Whose pools" hideLabel value={side} options={[['them', `${them.name}’s pools`], ['us', 'Our pools']]} onChange={setSide} />
        {name && <button type="button" className="plain" aria-expanded={all} onClick={() => setAll(!all)}>{all ? `Show only ${name}’s champions` : 'Show everybody’s champions'}</button>}
        <button type="button" className="plain" onClick={() => pastePools()} data-tip="From Google Sheets, Excel or a chat">Paste pools</button>
        <Files plan={plan} waiting={waiting} />
      </header>
      <div className="scroll" tabIndex={0} role="region" aria-label="The plan, game by game">
        <table className="games" data-one={(name && !all) || undefined} style={vars({ games: plan.best_of })}>
          <thead>
            <tr><td />{columns.map((g) => <th key={g} scope="col">Game {g}{g < start && <small>played</small>}</th>)}</tr>
          </thead>
          <tbody className="ours">
            {(['pick', 'ban'] as const).map((kind) => (
              <tr key={kind}>
                <th scope="row">{kind === 'pick' ? <>We take<small>Click one to put it in the plan</small></> : 'We ban'}</th>
                {columns.map((g) => (
                  <td key={g}>{g >= start && <Wants game={g} kind={kind} ideas={ideas(kind, g)} />}</td>
                ))}
              </tr>
            ))}
          </tbody>
          <tbody>
            {ROLES.map((role, r) => {
              const p = team.players[r]
              return (
                <tr key={role} data-target={(side === 'them' && role === target) || undefined}>
                  <PlayerHead player={p} team={team.id} />
                  {columns.map((g) => (g < start
                    ? <PlayedCell key={g} player={p} champion={plan.played[g - 1][side][role]} />
                    : p.known && <PoolCell key={g} player={p} board={board} team={t} r={r} g={g - start} game={g} />))}
                  {!p.known && <td colSpan={plan.games.length} className="blank">No pool to work with yet. <span>Click {p.player ?? 'the name'} to add what they play.</span></td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="hint">
        The bars show how often a player ends up on a champion outside their comfort pool. A crossed-out portrait is a comfort champion that is {edits.disabled && 'disabled, or '}most likely
        gone before that game starts. From {plan.runs.toLocaleString('en-US')} simulated series between {us.name} and {them.name}, with both teams drafting the way they and their players have on stage.
        {!target && ' No target is set, so this is what happens if we draft normally.'}
      </p>
    </section>
  )
}

function PlayerHead({ player, team }: { player: Player; team: string }) {
  const { editPlayer } = useApp()
  return (
    <th scope="row">
      <span>{roleName[player.role]}</span>
      <button type="button" className="name" onClick={() => editPlayer(team, player.role)} data-tip="Edit what they can play">{player.player ?? 'Nobody yet'}</button>
      <small>{player.known ? plural(player.champions.length, 'comfort champion') : 'Pool unknown'}</small>
    </th>
  )
}

function PoolCell({ player, board, team, r, g, game }: { player: Player; board: Board; team: number; r: number; g: number; game: number }) {
  const { edits } = useApp()
  const total = player.champions.length
  const chance = board.gone_by[team][r]
  const nGone = Math.round(total - board.left[team][g][r])
  const gone = new Set(Object.keys(chance).sort((a, b) => chance[b][g] - chance[a][g]).slice(0, nGone))
  const likely = board.likely[team][g][r].map(([c, share]) => `${c} ${pct(share)}`)
  return (
    <td>
      <Stroke value={board.off[team][g][r]} tip={`${pct(board.off[team][g][r])} off comfort in game ${game}\nMost likely picks: ${likely.join(', ')}`} />
      <small>{nGone ? `about ${total - nGone} of ${total} left` : `all ${total} left`}</small>
      <span className="paper">Likely: {likely.slice(0, 2).join(', ')}</span>
      <span className="pool">
        {player.champions.map((c) => (
          <Magnet key={c.champion} name={c.champion} size={26} gone={gone.has(c.champion)} order={game}
            tip={`${c.champion}\n${c.games ? plural(c.games, 'stage game') : 'Added by you'}\n${edits.disabled?.includes(c.champion) ? 'Disabled' : chance[c.champion][g] ? `${pct(chance[c.champion][g])} gone before game ${game}` : 'Still there'}`} />
        ))}
      </span>
    </td>
  )
}

function PlayedCell({ player, champion }: { player: Player; champion?: string }) {
  if (!champion) return <td />
  const comfort = player.champions.some((c) => c.champion === champion)
  return (
    <td className="done">
      <Magnet name={champion} size={40} tip="" />
      <span><b>{champion}</b><small>{!player.known ? 'pool unknown' : comfort ? 'comfort champion' : 'off comfort'}</small></span>
    </td>
  )
}

interface Idea { champion: string; why: string }

/** Champions in the plan for one game: the coach's own first (highlighted), then what the simulation suggests. */
function Wants({ game, kind, ideas }: { game: number; kind: Kind; ideas: Idea[] }) {
  const { series, edits, dispatch } = useApp()
  const leftOut = useLeftOut()
  const [adding, setAdding] = useState(false)
  const mine = series.wants[game]?.[kind] ?? []
  const toggle = (champion: string) => dispatch({ type: 'want', game, kind, champion })
  const clash = clashes(series, game, kind) // what the rest of the coach's own plan rules out here
  const rest = ideas.filter((i) => !mine.includes(i.champion) && !clash.has(i.champion))
  const live = [...mine.filter((c) => !leftOut(c)), ...rest.map((i) => i.champion)]
  return (
    <div className="wants">
      {mine.map((c) => {
        const why = leftOut(c)
        return (
          <Magnet key={c} name={c} size={36} planned gone={!!why} label={`Take ${c} out of the plan for game ${game}${why && `. ${why}`}`} onClick={() => toggle(c)}
            tip={`${c}\n${why || 'In the plan'}. Click to remove.`} />
        )
      })}
      {rest.map(({ champion: c, why }) => (
        <Magnet key={c} name={c} size={36} label={`Put ${c} in the plan for game ${game}`} onClick={() => toggle(c)} tip={`${why}\nClick to put it in the plan`} />
      ))}
      {live.length === 1 && <b aria-hidden="true">{live}</b>}
      {!live.length && <small>As usual</small>}
      <span className="paper">{live.join(', ')}</span>
      <button type="button" className="add" aria-expanded={adding} aria-label={`Add a ${kind} for game ${game}`} onClick={() => setAdding(!adding)}>+</button>
      {adding && <div className="popover"><ChampionPicker autoFocus label={`Champion to ${kind}`} exclude={new Set([...mine, ...clash, ...(edits.disabled ?? [])])} onPick={toggle} onClose={() => setAdding(false)} /></div>}
    </div>
  )
}
