import { useMemo, useState, type ReactNode } from 'react'
import { ROLES, useQuery, type Board, type Gain, type Kind, type PlanData, type Player, type Role, type Strength, type Target, type Who } from '../lib/api'
import { gameRange, pct, plural, roleName } from '../lib/format'
import { points, useWorth, type PickWorth, type WorthData } from '../lib/practice'
import { aimOf, planRequest, playedGames, useApp, type Aim } from '../lib/series'
import { vars } from '../lib/style'
import { useLeftOut } from '../lib/champions'
import { nobodyCan } from '../lib/share'
import { ChampionPicker, Choice, Fresh, Stroke } from '../parts/controls'
import { Disabled } from '../parts/Disabled'
import { Files } from '../parts/Files'
import { Magnet } from '../parts/Magnet'

const HOW: Record<Strength, string> = {
  lean: 'We take their champions whenever it’s close',
  commit: 'We take their champions even over ones we’d rather have',
}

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
            : 'In Fearless, every champion that gets picked is gone for the rest of the series. Keep picking from one player’s pool and they’re left with champions they haven’t played on stage.'}
        </p>
      </div>
      <Fresh query={query}>
        {plan ? <Loaded plan={plan} played={played} /> : !query.error && <p className="empty">Simulating the series</p>}
      </Fresh>
    </>
  )
}

function Loaded({ plan, played }: { plan: PlanData; played: number }) {
  const { series, edits, us, them } = useApp()
  const target = aimOf(series, plan)
  const board = plan.boards[target ? `${target.role}:${target.strength}` : 'none']
  const old = plan.teams[0].id !== us.id || plan.teams[1].id !== them.id // the last opponent's plan stays up while this one is worked out
  const { worth, loading } = useWorth(old ? null : target)
  return (
    <>
      <h1 className="paper">{us.name} against {them.name}, best of {plan.best_of}</h1>
      {edits.disabled && <p className="paper">{nobodyCan(edits.disabled)}</p>}
      <div className="aim">
        <Targets plan={plan} aim={target} />
        <Call plan={plan} target={target && plan.targets.find((t) => t.role === target.role)!} strength={target?.strength ?? 'lean'}>
          {(worth || loading || old) && <TakeFirst plan={plan} worth={worth} loading={loading || old} />}
        </Call>
        <PickOrder plan={plan} next={played + 1} />
      </div>
      <Sheet plan={plan} board={board} target={target?.role ?? null} worth={worth} />
    </>
  )
}

// ---- who to go after -----------------------------------------------------------------------------------

function Targets({ plan, aim }: { plan: PlanData; aim: Aim | null }) {
  const { dispatch, editPlayer } = useApp()
  const players = Object.fromEntries(plan.teams[1].players.map((p) => [p.role, p])) as Record<Role, Player>
  const unknown = plan.teams[1].players.filter((p) => !p.known)
  const late = gameRange(plan.late)
  return (
    <fieldset className="targets">
      <legend>How often each player is off their comfort champions in {late}</legend>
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

function Call({ plan, target, strength, children }: { plan: PlanData; target: Target | null; strength: Strength; children?: ReactNode }) {
  const { dispatch } = useApp()
  const name = target && plan.teams[1].players.find((p) => p.role === target.role)?.player
  if (!target)
    return (
      <section className="call">
        <h2>Draft normally</h2>
        <p>Choose a player and the sheet below shows which champions to take from them, and when bans start to help.</p>
      </section>
    )
  const cost = target.cost[strength]
  const bans = plan.late[0] === plan.games[0] ? 'and aim our bans at them too' : `and from game ${plan.late[0]} on we aim bans at them too`
  return (
    <section className="call">
      <h2>Go after {name}</h2>
      <Choice<Strength> label="How hard" hideLabel value={strength} options={[['lean', 'Lean in'], ['commit', 'Go all in']]}
        onChange={(s) => dispatch({ type: 'target', target: { role: target.role, strength: s } })} />
      <p className="big">
        <b>{pct(target[strength])}</b> {plan.late.length === 1 ? 'of the time off their comfort champions in' : 'of'} {gameRange(plan.late)}
        {plan.late.length > 1 && ' off their comfort champions'}, instead of {pct(target.normal)}.
      </p>
      <p>{HOW[strength]}, {bans}.</p>
      <p>
        {cost < 0.02
          ? 'It costs us nothing we can measure: our own players stay on comfort champions just as often.'
          : `The price: our own players are off comfort ${Math.round(cost * 100)} points more often.`}
      </p>
      {children}
    </section>
  )
}

/** The target's champions in the order of what taking each one in the next game does. Those in the plan come first. */
function TakeFirst({ plan, worth, loading }: { plan: PlanData; worth: WorthData | null; loading: boolean }) {
  const { series, dispatch } = useApp()
  const game = plan.games[0]
  if (!worth)
    return (
      <div className="first" aria-busy="true">
        <h3>Take first in game {game}</h3>
        <p className="hint">Working out which of their champions does the most</p>
      </div>
    )
  const name = playerOf(plan, worth.role)
  const mine = worth.picks.filter((p) => series.wants[game]?.pick.includes(p.champion))
  const best = helpful(worth)
  const most = best[0]?.gain ?? 0
  const shown = [...mine, ...best.filter((p) => !mine.includes(p))].slice(0, Math.max(4, mine.length))
  const rest = worth.picks.filter((p) => !shown.includes(p))
  const never = rest.find((p) => p.clear && p.can === false && points(p.gain) >= points(most))
  const weak = best.length ? rest.filter((p) => p.get >= 0.5 && p.gain < most / 3).map((p) => p.champion) : []
  const rare = rest.filter((p) => p.get < 0.5).map((p) => p.champion)
  const full = rare.length === worth.picks.length // our own plan already fills that role
  const only = worth.late.length === 1 && worth.late[0] === game // the next game is also the only late one
  const explain = best.length
    ? `How much more often ${name} is off comfort in ${gameRange(worth.late)} than if we take nothing from them${only ? '' : ` in game ${game}`}. `
    : !worth.picks.length
      ? `${name} has no comfort champion left to take.`
      : full
        ? `The plan for game ${game} leaves no room for one of ${name}’s champions.`
        : !never && `No single pick makes a difference we can measure for ${name}. `
  return (
    <div className="first" aria-busy={loading}>
      <h3>Take first in game {game}</h3>
      {shown.length > 0 && (
        <ol>
          {shown.map((p) => (
            <li key={p.champion}>
              <button type="button" aria-pressed={mine.includes(p)} onClick={() => dispatch({ type: 'want', game, kind: 'pick', champion: p.champion })}
                aria-label={`${p.champion}, ${plural(points(p.gain), 'point')}. In the plan for game ${game}`}
                data-tip={`${worthTip(p, plan, worth)}\n${mine.includes(p) ? 'In the plan. Click to remove.' : 'Click to put it in the plan'}`}>
                <Magnet name={p.champion} size={44} planned={mine.includes(p)} tip="" />
                <b>{p.champion}</b>
                <small>{signed(points(p.gain))}</small>
              </button>
            </li>
          ))}
        </ol>
      )}
      <p className="hint">
        {explain}
        {never && `${never.champion} would bring ${plural(points(never.gain), 'point')}, but ${never.player} has no stage games on it. `}
        {weak.length > 0 && `Hardly worth a pick: ${list(weak)}. `}
        {rare.length > 0 && !full && `Mostly banned or taken before we get to pick: ${list(rare)}.`}
      </p>
    </div>
  )
}

const signed = (n: number) => `${n < 0 ? '−' : '+'}${plural(Math.abs(n), 'point')}`
const playerOf = (plan: PlanData, role: Role) => plan.teams[1].players.find((p) => p.role === role)?.player
const list = (names: string[]) => (names.length < 2 ? names.join() : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`)

/** Champions that clearly do something and that our own player can play. */
const helpful = (worth: WorthData) => worth.picks.filter((p) => p.clear && p.can !== false)
const worthTip = (p: PickWorth, plan: PlanData, worth: WorthData) => {
  const ours = p.stage_games
    ? `${p.player} has ${plural(p.stage_games, 'stage game')} on it`
    : p.can === null ? `We don’t know yet whether ${p.player ?? 'our player'} plays it` : p.can ? `${p.player} has it ready` : `${p.player} has no stage games on it`
  return `${p.champion}\n${playerOf(plan, worth.role)} is off comfort ${plural(points(p.gain), 'point')} more often in ${gameRange(worth.late)} if we take it\n${ours}\nWe get it in ${pct(p.get)} of drafts once it’s in the plan`
}

function PickOrder({ plan, next }: { plan: PlanData; next: number }) {
  const { meta, series, dispatch } = useApp()
  const { games, blue_wins, first_wins } = meta.season
  const order = series.games[next - 1].usFirst
  const gains = plan.first_pick
  return (
    <section className="order">
      <div>
        <h3>Pick order in game {next}</h3>
        <Choice<boolean | null> label={`Pick order in game ${next}`} hideLabel value={order}
          options={[[null, 'Not decided'], [true, 'We pick first'], [false, 'They pick first']]}
          onChange={(usFirst) => dispatch({ type: 'setup', game: next, usFirst })} />
        {!gains ? (
          <p className="hint">The sheet below assumes this order, then alternates.</p>
        ) : games > 0 && (
          <p className="hint">
            Choose for the champions, not the odds: this season the team picking first won {pct(first_wins / games)} of {games} games, and blue side won {pct(blue_wins / games)}.
          </p>
        )}
      </div>
      {gains && (
        <>
          <Gains label="Picking first, we get more" rows={gains.gain_first} />
          <Gains label="Picking second, we get more" rows={gains.gain_second} />
        </>
      )}
      <Disabled />
    </section>
  )
}

function Gains({ label, rows }: { label: string; rows: Gain[] }) {
  if (!rows.length) return null
  return (
    <div className="gains">
      <p>{label}</p>
      {rows.map(([c, a, b]) => <Magnet key={c} name={c} size={36} tip={`${c}\n${pct(a)} of drafts when we pick first\n${pct(b)} when we pick second`} />)}
    </div>
  )
}

// ---- the sheet: game by game ---------------------------------------------------------------------------

function Sheet({ plan, board, target, worth }: { plan: PlanData; board: Board; target: Role | null; worth: WorthData | null }) {
  const { us, them, edits, pastePools } = useApp()
  const [side, setSide] = useState<Who>('them')
  const t = side === 'us' ? 0 : 1
  const team = plan.teams[t]
  const columns = Array.from({ length: plan.best_of }, (_, i) => i + 1)
  const start = plan.games[0]
  // For the next game we know which of their champions do the most. Later games show what we'd most often take.
  const first = worth ? helpful(worth).slice(0, 3).map((p): Idea => ({ champion: p.champion, why: worthTip(p, plan, worth) })) : []
  const ideas = (kind: Kind, g: number): Idea[] => {
    if (kind === 'pick' && g === start && first.length) return first
    const rows = (kind === 'pick' ? board.take : board.ban)?.[g - start] ?? []
    return rows.map(([champion, share]) => ({ champion, why: `${champion}\nWe ${kind} it in ${pct(share)} of ${plan.runs.toLocaleString('en-US')} simulated drafts` }))
  }
  return (
    <section className="sheet">
      <header>
        <h2>The plan, game by game</h2>
        <Choice<Who> label="Whose pools" hideLabel value={side} options={[['them', `${them.name}’s pools`], ['us', 'Our pools']]} onChange={setSide} />
        <button type="button" className="plain" onClick={() => pastePools()} data-tip="From Google Sheets, Excel or a chat">Paste pools</button>
        <Files plan={plan} />
      </header>
      <div className="scroll" tabIndex={0} role="region" aria-label="The plan, game by game">
        <table className="games" style={vars({ games: plan.best_of })}>
          <thead>
            <tr><td />{columns.map((g) => <th key={g} scope="col">Game {g}{g < start && <small>played</small>}</th>)}</tr>
          </thead>
          <tbody className="ours">
            {(['pick', 'ban'] as const).map((kind) => (
              <tr key={kind}>
                <th scope="row">{kind === 'pick' ? 'We take' : 'We ban'}<small>Click one to put it in the plan</small></th>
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
        The yellow bar is how often a player ends up on a champion outside their comfort pool. A struck magnet is a comfort champion that is {edits.disabled && 'disabled, or '}most likely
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
  const rest = ideas.filter((i) => !mine.includes(i.champion))
  return (
    <div className="wants">
      {mine.map((c) => (
        <Magnet key={c} name={c} size={36} planned gone={!!leftOut(c)} label={`Take ${c} out of the plan for game ${game}`} onClick={() => toggle(c)}
          tip={`${c}\n${leftOut(c) || 'In the plan'}. Click to remove.`} />
      ))}
      {rest.map(({ champion: c, why }) => (
        <Magnet key={c} name={c} size={36} label={`Put ${c} in the plan for game ${game}`} onClick={() => toggle(c)} tip={`${why}\nClick to put it in the plan`} />
      ))}
      {!mine.length && !rest.length && <small>As usual</small>}
      <span className="paper">{[...mine.filter((c) => !leftOut(c)), ...rest.map((i) => i.champion)].join(', ')}</span>
      <button type="button" className="add" aria-expanded={adding} aria-label={`Add a ${kind} for game ${game}`} onClick={() => setAdding(!adding)}>+</button>
      {adding && <div className="popover"><ChampionPicker autoFocus label={`Champion to ${kind}`} exclude={new Set([...mine, ...(edits.disabled ?? [])])} onPick={toggle} onClose={() => setAdding(false)} /></div>}
    </div>
  )
}
