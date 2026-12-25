import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, type Advice, type Player, type Role, type SeriesRow, type Side } from '../lib/api'
import {
  apply, blank, inTopFive, isDecided, picksOf, useClock, useFeed,
  type Drafted, type Expect, type Landed, type Message, type NextPlan, type Pace, type Start, type View,
} from '../lib/follow'
import { day, eventName, gameRange, pct, plural, roleName } from '../lib/format'
import { useApp } from '../lib/series'
import { vars } from '../lib/style'
import { Choice, Fresh, Stroke } from '../parts/controls'
import { Lanes, type LaneStep } from '../parts/Lanes'
import { Magnet } from '../parts/Magnet'

/** The way in: a short list of series to watch. */
export function FollowList() {
  const { meta, us, them } = useApp()
  const teams = [us, them].filter((t) => t.games > 0).map((t): [string, string] => [t.id, t.name])
  const [team, setTeam] = useState(teams[0]?.[0] ?? '')
  const query = useQuery<SeriesRow[]>(`/api/series?limit=40${team && `&team=${encodeURIComponent(team)}`}`)
  return (
    <>
      <p className="back"><a href="#/draft">Our own draft</a></p>
      <h1>Watch a series draft itself</h1>
      <p className="lead">
        Before every pick and ban the app says what it expects, then you see what happened. As soon as a draft is in, the plan for the next game is
        ready, and nobody had to type anything. Choose a long series: the last games are where players run out of champions.
      </p>
      <section className="real">
        <header>
          <h2>Which series?</h2>
          <Choice<string> label="Series of" hideLabel value={team} options={[...teams, ['', 'Everyone']]} onChange={setTeam} />
        </header>
        <Fresh query={query}>
          <ul className="results columns">
            {query.data?.filter((s) => s.games > 1).slice(0, 16).map((s) => (
              <li key={s.series_id}>
                <a href={`#/draft/follow/${s.series_id}`}>
                  <b>{s.score[0]}–{s.score[1]}</b>
                  <span>{s.teams[0]} against {s.teams[1]}</span>
                  <small>{day(s.date)}, {plural(s.games, 'game')}</small>
                </a>
              </li>
            ))}
          </ul>
        </Fresh>
        <p className="hint">
          {meta.data.source === 'grid'
            ? 'The app reads the recorded match feed line by line, the way it came in during the match, but without the waiting.'
            : `The picks and bans ${meta.data.demo ? 'are made up, like everything in this demo' : 'are real, and so is their order'}. Nobody wrote down when each one was made, so the page sets its own pace.`}
          {' '}It hasn’t been connected to a live match yet.
        </p>
      </section>
    </>
  )
}

/** A series that drafts itself. Nothing here changes the coach's own series, except the button that says so. */
export function Follow({ id }: { id: string }) {
  const { meta, series } = useApp()
  const { messages, connection, retry } = useFeed(`/api/follow/${encodeURIComponent(id)}?us=${encodeURIComponent(series.us)}&them=${encodeURIComponent(series.them)}`)
  const clock = useClock(messages)
  const { at, playing, play, jump, step } = clock
  const view = useMemo(() => messages.slice(0, at).reduce(apply, blank), [messages, at])
  const { start, last } = view
  const draft = view.drafts[view.drafts.length - 1] as Drafted | undefined
  const over = last?.kind === 'over'
  const drafting = !!last && ['draft', 'expect', 'action', 'back'].includes(last.kind)
  const games = [...new Set(messages.slice(0, clock.furthest).flatMap((m) => (m.kind === 'draft' ? [m.game] : [])))]

  const title = start && draft && `${start.teams[start.us].name} against ${start.teams[start.them].name}, game ${draft.game}`
  useEffect(() => {
    if (!title) return
    const before = document.title
    document.title = title
    return () => {
      document.title = before
    }
  }, [title])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const on = e.target instanceof Element ? e.target : null
      if (e.ctrlKey || e.metaKey || e.altKey || on?.closest('input, select, textarea, dialog')) return
      if (e.key === ' ' && !on?.closest('button, a')) play(!playing)
      else if (e.key === 'ArrowRight') step(1)
      else if (e.key === 'ArrowLeft') step(-1)
      else return
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [play, playing, step])

  const [head, sub] = start && draft ? say(view, start, draft, meta.data.source === 'grid', !clock.more) : ['', '']
  const named = view.drafts.flatMap((d) => d.steps).filter((s) => s.champion)
  const right = named.filter(inTopFive).length
  const coming = messages[at] as Message | undefined // while a new game is announced, its first expectation is up already
  const goTo = (k: number) => { // a step that's in, or the open one: that means go on
    if (k >= draft!.steps.length) return step(1)
    play(false)
    jump(messages.slice(0, at).findLastIndex((m) => m.kind === 'action' && m.game === draft!.game && m.step === k))
  }
  return (
    // after a click the keys go back to playing and stepping, instead of pressing or changing what was clicked
    <div className="follow" onPointerUp={() => setTimeout(() => (document.activeElement as HTMLElement | null)?.blur())}>
      <header className="follow-bar">
        <div>
          {start
            ? <h1>{start.teams[start.us].name} <span>{view.score[0]}–{view.score[1]}</span> {start.teams[start.them].name}</h1>
            : <h1>{connection.state === 'refused' ? 'That series isn’t in the data' : 'Opening the match feed'}</h1>}
          {draft && (
            <Choice<number> label="Game" value={draft.game} options={games.map((g) => [g, `${g}`])}
              onChange={(g) => jump(messages.findLastIndex((m) => m.kind === 'draft' && m.game === g))} />
          )}
          <a href="#/draft/follow">Choose another series</a>
        </div>
        {start && (
          <div>
            <small>Best of {start.best_of}. {eventName(start.event)}, {start.stage}, {day(start.date)}</small>
            <div className="follow-controls">
              {over
                ? <button type="button" className="main" onClick={() => { jump(0); play(true) }}>Play it again</button>
                : <button type="button" className="main" onClick={() => play(!playing)}>{playing ? 'Pause' : at > 2 ? 'Continue' : 'Start'}</button>}
              <button type="button" disabled={!clock.more} onClick={() => step(1)}>Next step</button>
              <button type="button" disabled={!drafting || clock.rushing} onClick={clock.finishDraft}>Finish this draft</button>
              <Choice<Pace> label="Pace" value={clock.pace} options={[['slow', 'Slow'], ['normal', 'Normal'], ['fast', 'Fast']]} onChange={clock.setPace} />
            </div>
          </div>
        )}
      </header>
      <Fresh query={{ data: start, loading: connection.state === 'opening' && !messages.length, error: connection.state === 'refused' ? connection.problem : undefined }}>
        {connection.state === 'lost' && <p className="problem" role="alert">{connection.problem} <button type="button" className="plain" onClick={retry}>Try again now</button></p>}
        {start && draft && (
          <>
            <div className="follow-now">
              <p className="follow-line"><b style={vars({ chars: head.length })}>{head}</b><span>{sub}</span></p>
              <p className="follow-tally">{named.length > 0 && <><b key={right}>{right} of {named.length}</b> picks and bans were among the app’s five best guesses</>}</p>
            </div>
            <p className="sr" role="status">{last?.kind !== 'expect' ? `${head}. ${sub}.` : draft.steps.length ? `${landed(draft, start)}. ${guess(draft.steps[draft.steps.length - 1])}.` : ''}</p>
            <Board draft={draft} start={start} current={last?.kind === 'action' ? draft.steps.length - 1 : drafting ? draft.steps.length : undefined} onSelect={goTo} />
            <div className="room">
              <Bench side="blue" view={view} start={start} />
              <section className="turn">
                {over ? <TheEnd view={view} start={start} />
                  : view.plan ? <NextGame plan={view.plan} view={view} start={start} />
                    : drafting ? <Guesses expect={draft.expect ?? (coming?.kind === 'expect' ? coming : undefined)} landed={last?.kind === 'action' ? last : undefined} />
                      : <RanOut view={view} start={start} />}
              </section>
              <Bench side="red" view={view} start={start} />
            </div>
          </>
        )}
      </Fresh>
      {/* the next portraits, loaded ahead so they don't pop in */}
      <div hidden>{messages.slice(at, at + 4).flatMap((m) => (m.kind === 'expect' ? m.top.map((a) => a.champion) : m.kind === 'action' && m.champion ? [m.champion] : [])).map((c, i) => <Magnet key={i} name={c} />)}</div>
    </div>
  )
}

// ---- the one big line ----

const PLACES = ['first', 'second', 'third', 'fourth', 'fifth']
const guess = (s: Landed) =>
  !s.champion ? 'The feed has none here, so there was nothing to guess'
    : s.rank === null ? 'New to the data that day, so not on the app’s list'
      : s.rank <= 5 ? `The app’s ${PLACES[s.rank - 1]} guess` : `Number ${s.rank} on the app’s list`

const landed = (draft: Drafted, start: Start) => {
  const s = draft.steps[draft.steps.length - 1]
  const { name } = start.teams[draft[s.side]]
  return s.champion ? `${name} ${s.action === 'pick' ? 'picked' : 'banned'} ${s.champion}` : `No ban by ${name}`
}

/** What just happened or comes next, and a second, smaller line about it. */
function say(view: View, start: Start, draft: Drafted, timed: boolean, waiting: boolean): [string, string] {
  const name = (team: string) => start.teams[team].name
  const m = view.last!
  const [x, y] = view.score
  const ahead = name(x > y ? start.us : start.them)
  const score = `${Math.max(x, y)}–${Math.min(x, y)}`
  switch (m.kind) {
    case 'expect':
      return [`${name(draft[m.side])} to ${m.action}`, `The app’s first guess is ${m.top[0].champion}, ${pct(m.top[0].probability!)}`]
    case 'action':
      return [landed(draft, start), waiting && m.step === 19 && m.game < start.best_of ? `${guess(m)}. Working out the plan for game ${m.game + 1}` : guess(m)]
    case 'back':
      return ['Taken back', `The draft goes on from step ${m.step + 1}`]
    case 'plan':
    case 'played':
      return view.plan
        ? [`The plan for game ${view.plan.game} is ready`, `Worked out in ${view.plan.seconds < 1 ? 'under a second' : `${view.plan.seconds.toFixed(1)} seconds`}, right after the last pick of game ${draft.game}`]
        : [`Game ${draft.game} is drafted`, 'It’s the last game, so there’s nothing left to plan']
    case 'result':
      return [
        `${name(m.winner)} won game ${m.game} in ${m.minutes} minutes`,
        isDecided(view) ? 'That decides the series' : `${x === y ? `It’s ${score}` : `${ahead} lead ${score}`}. ${m.game * 10} champions are gone for the rest of the series`,
      ]
    case 'over':
      return [
        x === y ? `${name(start.us)} and ${name(start.them)} drew ${score}` : `${ahead} won the series ${score}`,
        `${new Set(view.drafts.flatMap(picksOf)).size} different champions in ${plural(view.drafts.length, 'game')}`,
      ]
    default:
      return [
        draft.again ? `Game ${draft.game} starts over` : `Game ${draft.game}`,
        `${name(draft[draft.first])} pick first, on the ${draft.first} side${draft.wait && timed ? `. This draft began ${Math.round(draft.wait / 60)} minutes after game ${draft.game - 1} ended` : ''}`,
      ]
  }
}

// ---- the draft ----

function Board({ draft, start, current, onSelect }: { draft: Drafted; start: Start; current?: number; onSelect: (step: number) => void }) {
  const { meta } = useApp()
  const box = useRef<HTMLDivElement>(null)
  const latest = Math.min(draft.steps.length, 19)
  useEffect(() => { // on a phone the lanes are wider than the screen: keep the latest step in view
    const scroller = box.current?.querySelector('.lanes-scroll')
    const step = box.current?.querySelectorAll('.step')[latest]
    if (!scroller || !step || scroller.scrollWidth <= scroller.clientWidth) return
    const [a, b] = [scroller.getBoundingClientRect(), step.getBoundingClientRect()]
    scroller.scrollBy({ left: b.left + b.width / 2 - a.left - a.width / 2, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [latest, draft.game])
  const steps = meta.draft_order.map(({ action, who }, i): LaneStep => {
    const side = (who === 'first') === (draft.first === 'blue') ? 'blue' : 'red'
    const s = draft.steps[i] as Landed | undefined
    return s ? { action, side, champion: s.champion, planned: inTopFive(s), tip: `${s.champion || 'No ban'}\n${guess(s)}` } : { action, side }
  })
  return (
    <div ref={box}>
      <Lanes names={{ blue: start.teams[draft.blue].name, red: start.teams[draft.red].name }} steps={steps} current={current} onSelect={onSelect} />
    </div>
  )
}

const why = (a: Advice) => (a.player_games ? `${a.player}, ${plural(a.player_games, 'stage game')}` : `New for ${a.player}`)

/** What the app expects at this step, and once it's in, which guess was right. */
function Guesses({ expect, landed }: { expect?: Expect; landed?: Landed }) {
  return (
    <>
      <h2>The app’s five best guesses</h2>
      <ol className="options follow-guesses" data-landed={!!landed || undefined}>
        {expect?.top.map((a, i) => (
          <li key={i} data-hit={a.champion === landed?.champion || undefined}>
            <Magnet name={a.champion} size={52} tip="" />
            <span><b>{a.champion}</b><small>{why(a)}</small></span>
            <Stroke value={a.probability!} />
          </li>
        ))}
        {landed?.champion && !inTopFive(landed) && (
          <li key="missed" data-hit>
            <Magnet name={landed.champion} size={52} tip="" />
            <span><b>{landed.champion}</b><small>{landed.about ? why(landed.about) : guess(landed)}</small></span>
            {landed.about && <Stroke value={landed.about.probability!}>{landed.about.probability! < .005 ? 'under 1%' : undefined}</Stroke>}
          </li>
        )}
      </ol>
    </>
  )
}

/** One team. During a draft: who is on what. After a game: what each of them has left. */
function Bench({ side, view, start }: { side: Side; view: View; start: Start }) {
  const draft = view.drafts[view.drafts.length - 1]
  const team = start.teams[draft[side]]
  const after = view.last?.kind === 'result' && !isDecided(view)
  const before = new Set(view.drafts.slice(0, -1).flatMap(picksOf))
  const now = after ? picksOf(draft) : draft.steps.map((s) => s.champion) // a ban is only for this game
  return (
    <section className="bench">
      <h2><i className={`side ${side}`} />{team.name}{after && <small>What’s left for game {draft.game + 1}</small>}</h2>
      <ul>
        {team.players.map((row) => {
          const on = after ? undefined : seat(draft, side, row)
          const left = row.champions.filter((c) => !before.has(c.champion) && !now.includes(c.champion)).length
          let struck = 0
          return (
            <li key={row.role}>
              <div>
                <b>{on?.player ?? row.player ?? 'Nobody yet'}</b>
                <small>{roleName[row.role]}{!on && row.known && <>, {left ? `${left} left` : <em>none left</em>}</>}</small>
              </div>
              {on ? (
                <div className="picked">
                  <Magnet name={on.champion} size={48} tip="" />
                  <span><b>{on.champion}</b><small>{on.off ? <em data-final={!!draft.played || undefined}>Off comfort</em> : on.games ? plural(on.games, 'stage game') : 'Pool unknown'}</small></span>
                </div>
              ) : row.champions.length ? (
                <div className="pool">
                  {row.champions.map((c) => (
                    <span key={c.champion} data-old={before.has(c.champion) || undefined}>
                      <Magnet name={c.champion} size={26} gone={before.has(c.champion) || now.includes(c.champion)} order={after && now.includes(c.champion) ? struck++ : 0}
                        tip={`${c.champion}\n${plural(c.games, 'stage game')}`} />
                    </span>
                  ))}
                </div>
              ) : <small>Pool unknown</small>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Who sits on what. Until the game starts the roles are worked out from the picks, then the feed says who plays what. */
function seat(draft: Drafted, side: Side, row: Player) {
  const real = draft.played?.find((p) => p.side === side && p.role === row.role)
  if (real) return { player: real.player, champion: real.champion, games: real.games_before, off: real.off && row.known }
  const champion = Object.keys(draft.roles[side]).find((c) => draft.roles[side][c] === row.role)
  const games = row.champions.find((c) => c.champion === champion)?.games ?? 0
  return champion ? { player: row.player, champion, games, off: !games && row.known } : undefined
}

// ---- between games ----

/** The plan for the next game, short enough to read out. */
function NextGame({ plan, view, start }: { plan: NextPlan; view: View; start: Start }) {
  const { series } = useApp()
  const mine = start.us === series.us
  const nameOf = (team: string, role: Role) => start.teams[team].players.find((p) => p.role === role)?.player
  const [first, ...others] = plan.targets
  const low = others.sort((a, b) => b.normal - a.normal).slice(0, 2)
  const [own] = (Object.entries(plan.ours) as [Role, number][]).sort((a, b) => b[1] - a[1])
  return (
    <>
      <h2>{mine ? `Our plan for game ${plan.game}` : `What ${start.teams[start.us].name} can do in game ${plan.game}`}</h2>
      {first ? (
        <>
          <p className="follow-aim">Go after <b>{nameOf(start.them, first.role)}</b></p>
          <p>How often {nameOf(start.them, first.role)} is off comfort in {gameRange(plan.late)}</p>
          <div className="bars">
            <div><span>Taking from their pool</span><Stroke value={first.lean} /></div>
            <div><span>Drafting normally</span><Stroke value={first.normal} /></div>
          </div>
          {first.order.length > 0 && (
            <div className="follow-take">
              <h3>Take the first one that’s free</h3>
              <ul>{first.order.slice(0, 5).map((c) => <li key={c.champion}><Magnet name={c.champion} size={48} tip="" /><small>{c.champion}</small></li>)}</ul>
            </div>
          )}
        </>
      ) : <p>We don’t know enough about {start.teams[start.them].name}’s players to pick one to go after.</p>}
      <dl>
        {low.length > 0 && <div><dt>Also running low</dt><dd>{low.map((t) => `${nameOf(start.them, t.role)} ${pct(t.normal)}`).join(', ')}</dd></div>}
        {own && <div><dt>On {mine ? 'our' : `${start.teams[start.us].name}’s`} side</dt><dd>{nameOf(start.us, own[0])} {pct(own[1])}</dd></div>}
      </dl>
      <Keep view={view} start={start} />
    </>
  )
}

/** Who ran out: everyone who had to play a champion they hadn't played three stage games on. */
function RanOut({ view, start }: { view: View; start: Start }) {
  const rows = new Map<string, { player: string; team: string; on: string[] }>()
  for (const d of view.drafts)
    for (const { side, role, player, champion, off } of d.played ?? []) {
      const { name: team, players } = start.teams[d[side]]
      if (!off || !players.find((p) => p.role === role)?.known) continue // nobody runs out of champions we've never seen
      const row = rows.get(team + player) ?? { player, team, on: [] }
      rows.set(team + player, { ...row, on: [...row.on, champion] })
    }
  const list = [...rows.values()].sort((a, b) => b.on.length - a.on.length)
  return (
    <>
      <h2>Who was off comfort</h2>
      {list.length ? (
        <ul className="follow-off">
          {list.slice(0, 5).map((r) => (
            <li key={r.team + r.player}>
              <span><b>{r.player}</b><small>{r.team}</small></span>
              <span>{r.on.map((c) => <Magnet key={c} name={c} size={40} />)}</span>
              <span>{r.on.length} of {plural(view.drafts.length, 'game')}</span>
            </li>
          ))}
        </ul>
      ) : <p>Nobody. Everyone was on a comfort champion the whole time.</p>}
      {list.length > 5 && <p>Also {list.slice(5).map((r) => r.player).join(', ')}.</p>}
    </>
  )
}

function TheEnd({ view, start }: { view: View; start: Start }) {
  return (
    <>
      <RanOut view={view} start={start} />
      <Keep view={view} start={start} />
      <p><a href={`#/proof/${start.series_id}`}>Look back at every step</a></p>
    </>
  )
}

/** Puts the drafts seen so far into the coach's own series. Nothing on this page touches it otherwise. */
function Keep({ view, start }: { view: View; start: Start }) {
  const { series, dispatch } = useApp()
  const done = view.drafts.filter((d) => d.steps.length === 20)
  if (start.us !== series.us || !done.length) return null
  const same = series.them === start.them
  const old = series.games.filter((g) => g.steps.length).length
  const keep = () => {
    dispatch({ type: 'teams', us: start.us, them: start.them })
    dispatch({ type: 'bestOf', bestOf: start.best_of })
    for (let game = 1; game <= series.games.length; game++) dispatch({ type: 'clear', game })
    for (const d of done) {
      const usSide = d.blue === start.us ? 'blue' : 'red'
      dispatch({ type: 'setup', game: d.game, usSide, usFirst: d.first === usSide })
      d.steps.forEach((s, at) => dispatch({ type: 'place', game: d.game, at, champion: s.champion }))
    }
    window.location.hash = '#/plan'
  }
  return (
    <div className="follow-keep">
      <button type="button" onClick={keep}>Put {done.length === 1 ? 'this draft' : `these ${done.length} drafts`} in our plan</button>
      {!same ? <p className="hint">This switches our plan to {start.teams[start.them].name} and replaces any drafts entered there.</p>
        : old > 0 && <p className="hint">This replaces the {old === 1 ? 'draft' : `${old} drafts`} already in our plan.</p>}
    </div>
  )
}
