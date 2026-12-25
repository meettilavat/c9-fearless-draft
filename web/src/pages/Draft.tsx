import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from 'react'
import { ROLES, useQuery, type Advice, type DraftAdvice, type Kind, type PlanData, type PoolRow, type Role, type Side, type Who } from '../lib/api'
import { useChampions, useLeftOut } from '../lib/champions'
import { gameRange, plural, roleName } from '../lib/format'
import { lastChoice, needsRanking, ranked, rowsOf, useAhead, useGamePlan, wishOf, type Effect, type Wish } from '../lib/lookahead'
import { search } from '../lib/search'
import { aimOf, bansBefore, isDone, lockedBefore, pickedAfter, picksOf, playedGames, stepsOf, useApp, type Aim } from '../lib/series'
import { and } from '../lib/share'
import { Done, Final } from '../parts/AfterDraft'
import { Choice, Fresh, Stroke } from '../parts/controls'
import { DisabledHere } from '../parts/Disabled'
import { Lanes } from '../parts/Lanes'
import { Magnet } from '../parts/Magnet'

const PAUSE = 750, QUICK = 260 // how long a step takes that goes by itself, so it can be followed
const READ = 3000 // and how long the review of a game stays when the whole series does

type Reply = DraftAdvice & { reply?: string } // reply: what the other team does, when it drafts by itself

export function Draft() {
  const { meta, series, edits, us, them, dispatch } = useApp()
  const leftOut = useLeftOut()
  const [chosen, setChosen] = useState<number | null>(null)
  const [fixing, setFixing] = useState<number | null>(null) // a step being replaced
  const [setting, setSetting] = useState(false) // sides and pick order are open to change
  const [until, setUntil] = useState(0) // up to this game, our own turns go by themselves too
  const over = playedGames(series) >= series.bestOf
  const upNext = Math.min(playedGames(series) + 1, series.bestOf)
  const n = Math.min(chosen ?? upNext, series.bestOf)
  const game = series.games[n - 1]
  const steps = stepsOf(meta, game)
  const at = fixing ?? game.steps.length
  const turn = at < 20 ? steps[at] : null
  const locked = useMemo(() => lockedBefore(meta, series, n), [meta, series, n])
  const picking = turn?.action === 'pick'
  const later = useMemo(() => (picking ? pickedAfter(meta, series, n) : []), [picking, meta, series, n])
  const gone = useMemo(() => new Set([...locked, ...later, ...(edits.disabled ?? []), ...game.steps.filter((c, i) => c && i !== fixing)]), [locked, later, edits, game, fixing])
  const alone = series.rehearsal !== undefined // the other team drafts by itself
  const theirs = alone && turn?.who === 'them' && fixing === null && n === upNext // and it's their turn

  // The plan says whom to go after, until the coach or the first step settles that. From then on it's the same player to the end.
  const { request, plan, waiting } = useGamePlan(n, !!turn || series.target === 'best')
  const aim = plan ? aimOf(series, plan) : series.target === 'best' ? null : series.target
  const begun = series.games.some((g) => g.steps.length)
  useEffect(() => {
    if (series.target === 'best' && aim && begun) dispatch({ type: 'target', target: aim })
  }, [series.target, aim, begun, dispatch])

  // It also says what to take and ban in this game. That comes first, and then what is good for this game anyway.
  const made = (action: Kind) => steps.slice(0, at).flatMap((s, i) => (s.who === 'us' && s.action === action && game.steps[i] ? [game.steps[i]] : []))
  const wish = turn?.who === 'us' ? wishOf(plan, aim, n, turn.action, Object.fromEntries(Object.entries(series.wants).filter(([g]) => +g <= series.bestOf)), { pick: made('pick'), ban: made('ban') }, gone) : null
  const query = useQuery<Reply>('/api/draft', {
    us: series.us, them: series.them, us_side: game.usSide, first_side: steps[0].side, locked: [...locked, ...later], bans_before: bansBefore(meta, series, n),
    planned: wish ? [...new Set([...wish.own, ...wish.theirs, ...wish.other])].slice(0, 20) : [], edits,
    actions: game.steps.slice(0, at).map((champion, i) => ({ action: steps[i].action, side: steps[i].side, champion })),
    ...(theirs && { seed: series.rehearsal }),
  })
  const waits = query.loading || !!query.error // what's on screen is still about the step before
  // The list on screen can be from before the coach's last change, and a champion can be gone since then.
  const advice = useMemo(() => query.data && {
    ...query.data, suggested: query.data.suggested.filter((a) => !gone.has(a.champion)), predicted: query.data.predicted.filter((a) => !gone.has(a.champion)),
  }, [query.data, gone])
  const whose = turn && (turn.action === 'pick') === (turn.who === 'us') ? 'us' : 'them' // whose champions this step is about
  const why = (a: Advice) => {
    const known = advice?.pools[whose].find((r) => r.role === a.role)?.champions.length
    if (a.player_games) return `${a.player}, ${plural(a.player_games, 'stage game')}`
    return a.added ? `${a.player}, added by you` : known ? `New for ${a.player}` : `We don’t know yet what ${a.player ?? 'this player'} plays`
  }
  const target = aim ? advice?.pools.them.find((r) => r.role === aim.role) : undefined
  const theirRoles = advice?.roles[game.usSide === 'blue' ? 'red' : 'blue'] ?? {}
  const seated = turn?.action === 'ban' && Object.values(theirRoles).some((r) => r === aim?.role) // then a ban can't reach the target any more
  const rows = wish ? rowsOf(turn!.action, advice?.suggested ?? [], seated ? { ...wish, theirs: [] } : wish, target?.champions.map((c) => c.champion) ?? []) : { own: [], theirs: [], today: [] }
  const auto = alone && n <= until && fixing === null // the rest plays out by itself, our own turns too
  const rank = !!wish && needsRanking(rows.theirs, wish)
  const asked = query.loading || (auto && !rank) ? [] : rows.theirs.map((a) => a.champion)
  const { ahead, looking } = useAhead(request, aim, game.usFirst ?? true, game.steps.slice(0, at), asked, rank)
  if (rank) rows.theirs = ranked(rows.theirs, ahead)
  const unsure = rank && looking // which of them comes first
  const ours = [...rows.own, ...rows.theirs, ...rows.today]

  const show = (g: number) => {
    setChosen(g)
    setFixing(null)
  }
  const look = (g: number) => {
    setUntil(0) // someone who looks around doesn't want the drafts to run on
    show(g)
  }
  const step = (champion: string) => {
    dispatch({ type: 'place', game: n, at, champion })
    show(n) // stay with this game when its last step falls
  }
  const place = (champion: string) => {
    if (gone.has(champion)) return
    step(champion)
    setSetting(false)
  }
  const take = (champion: string) => { // from a list, which has to be the one for this step
    if (!waits) place(champion)
  }
  const back = alone ? lastChoice(steps, game.steps.length) : game.steps.length - 1 // to our last decision, or by one step
  const undo = () => {
    dispatch({ type: 'undo', game: n, to: back ?? 0 })
    setUntil(0)
  }
  const clear = () => {
    dispatch({ type: 'clear', game: n })
    show(n)
    setUntil(0)
  }
  const again = () => {
    dispatch({ type: alone ? 'again' : 'restart' })
    show(1)
    setUntil(0)
  }
  const rehearse = (on: boolean) => dispatch({ type: 'rehearse', seed: on ? crypto.getRandomValues(new Uint32Array(1))[0] : null })

  // What goes by itself: the other team's turns in a rehearsal, and ours once the coach lets the rest play out.
  const next = waits ? undefined : theirs ? advice?.reply : auto && turn?.who === 'us' && !waiting && !looking ? ours[0]?.champion : undefined
  const stepOn = useEffectEvent(step)
  useEffect(() => {
    if (!next) return
    const timer = setTimeout(() => stepOn(next), auto ? QUICK : PAUSE)
    return () => clearTimeout(timer)
  }, [next, n, at, auto])
  const turning = !turn && auto && n < until
  const turnOver = useEffectEvent(() => show(n + 1))
  useEffect(() => {
    if (!turning) return
    const timer = setTimeout(turnOver, READ)
    return () => clearTimeout(timer)
  }, [turning])

  // Keys 1 to 5 take what the list shows there, as long as nothing is typed.
  const list = theirs || !turn || unsure || waits ? [] : turn.who === 'us' ? ours : (advice?.predicted ?? [])
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    const field = e.target instanceof HTMLElement ? e.target : null
    if (!turn || !/^[1-9]$/.test(e.key) || e.ctrlKey || e.metaKey || e.altKey) return
    if (field?.closest('dialog, select') || (field instanceof HTMLInputElement && field.type === 'search' && field.value)) return
    e.preventDefault() // also when the list has no such row or isn't there yet: the number isn't the start of a name
    const choice = list[+e.key - 1]
    if (choice && !e.repeat) take(choice.champion)
  })
  useEffect(() => {
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  useEffect(() => { // on a narrow screen the lanes scroll, and the current step should be in sight
    const now = document.querySelector('.lanes-scroll .step[aria-current]'), lanes = now?.closest('.lanes-scroll')
    if (now && lanes) lanes.scrollBy({ left: now.getBoundingClientRect().left - lanes.getBoundingClientRect().left - lanes.clientWidth / 2, behavior: 'smooth' })
  }, [at, n])

  const fresh = !game.steps.length
  const after = [...locked, ...picksOf(meta, game), ...(edits.disabled ?? [])] // what stays gone once this draft is over
  const sides = (
    <>
      <Choice<Side> label="We’re on" value={game.usSide} options={[['blue', 'Blue'], ['red', 'Red']]} onChange={(usSide) => dispatch({ type: 'setup', game: n, usSide })} />
      <Choice<boolean> label="First pick" value={game.usFirst ?? true} options={[[true, 'Us'], [false, 'Them']]} onChange={(usFirst) => dispatch({ type: 'setup', game: n, usFirst })} />
    </>
  )
  const whoDrafts = <Choice<boolean> label={`${them.name}’s turns`} value={alone} options={[[false, 'We enter them'], [true, 'The app plays them']]} onChange={rehearse} />
  const names = { [game.usSide]: us.name, [game.usSide === 'blue' ? 'red' : 'blue']: them.name } as Record<Side, string>
  const did = (action: Kind, champions: string[]) => `${them.name} ${action === 'pick' ? 'took' : 'banned'} ${and(champions)}.`
  const news = alone && fixing === null && turn ? steps.slice(0, at).flatMap((s, i) => (i > (back ?? -1) && game.steps[i] ? [{ ...s, champion: game.steps[i] }] : [])) : []
  const bench = (side: Side) => {
    const who = (side === 'blue') === (game.usSide === 'blue') ? 'us' : 'them'
    return advice && (
      <Bench who={who} name={names[side]} side={side} rows={advice.pools[who]} roles={advice.roles[side]} aimed={who === 'them' ? aim?.role : undefined}
        verb={whose === who && !theirs ? turn?.action : undefined} onPlace={take} />
    )
  }
  return (
    <>
      <header className="draft-head">
        <h1>Game {n}</h1>
        <Choice<number> label="Game" hideLabel value={n} onChange={look}
          options={Array.from({ length: series.bestOf }, (_, i) => [i + 1, isDone(series.games[i]) ? `${i + 1} done` : `${i + 1}`])} />
        <div className="files">
          {fresh ? sides : (
            <>
              <button type="button" disabled={fixing === null && back === null} onClick={() => (fixing === null ? undo() : setFixing(null))}>{fixing === null ? 'Undo' : 'Keep it as it was'}</button>
              <button type="button" onClick={clear}>Clear game {n}</button>
            </>
          )}
          <a href="#/draft/follow" data-tip="Watch a series&#10;It drafts itself from the match feed">Watch a series</a>
        </div>
      </header>
      <div className="draft-goal">
        <Goal aim={aim} pools={advice?.pools.them ?? []} waiting={waiting && !plan}
          left={target?.champions.filter((c) => (turn ? !c.gone : !after.includes(c.champion))).length} />
        {fresh ? whoDrafts : (
          <p>
            We’re on {game.usSide} and pick {(game.usFirst ?? true) ? 'first' : 'second'}. {alone ? `The app plays ${them.name}.` : `We enter ${them.name}’s turns.`}{' '}
            <button type="button" className="plain" aria-expanded={setting} onClick={() => setSetting(!setting)}>Change</button>
          </p>
        )}
        {setting && !fresh && <div className="files">{sides}{whoDrafts}</div>}
      </div>

      <Lanes names={names} current={at} onSelect={(i) => setFixing(i < game.steps.length ? i : null)}
        steps={steps.map((s, i) => ({ ...s, champion: game.steps[i], tip: `${game.steps[i] || 'No ban'}\nClick to change it` }))} />

      <Fresh query={query}>
        {advice && !turn && over && n === series.bestOf ? (
          <Final aim={aim} n={n} alone={alone} onAgain={again} />
        ) : advice && (
          <div className="room drafting">
            <section className="turn">
              {!turn ? (
                <Done key={n} aim={aim} n={n} target={target} next={series.games[n] && isDone(series.games[n]) ? `Go to game ${n + 1}` : `Draft game ${n + 1}`}
                  onNext={n < series.bestOf ? () => show(n + 1) : undefined} onRest={alone && !turning && n < series.bestOf && n + 1 === upNext ? () => setUntil(series.bestOf) : undefined}
                  onStop={turning ? () => setUntil(0) : undefined} />
              ) : (
                <>
                  <h2>{turn.who === 'us' ? `Our ${turn.action}` : `${them.name} ${turn.action === 'pick' ? 'picks' : 'bans'}`}</h2>
                  {fixing !== null && <p className="news">Changing step {at + 1}.</p>}
                  {news.length > 0 && <p className="news">{did(news[news.length - 1].action, news.map((s) => s.champion))}</p>}
                  {turn.who === 'us' ? (
                    <>
                      <p className="hint">{about(turn.action, n, plan, target, wish!, rows.theirs, advice.suggested, gone, seated, query.loading || looking || ahead?.base !== undefined)}</p>
                      <ol className="options" aria-busy={looking}>
                        {rows.own.map((a) => <Row key={a.champion} name={a.champion} why={why(a)} own planned onPlace={take} />)}
                        {rows.theirs.map((a, i) => (
                          <Row key={a.champion} name={a.champion} why={why(a)} own={wish!.own.includes(a.champion)} planned={wish!.planned.includes(a.champion)} unsure={unsure} onPlace={take}>
                            <Outcome effect={ahead?.options.find((o) => o.champion === a.champion)} first={!i} looking={looking} />
                          </Row>
                        ))}
                        {rows.theirs.length > 0 && (
                          <li className="base">
                            <span>{wish!.done.length ? 'No more of theirs' : 'None of theirs'}</span>
                            {ahead?.base !== undefined && (ahead.options[0].clear ? <Stroke value={ahead.base} /> : <span className="same">Just as good</span>)}
                          </li>
                        )}
                        {rows.today.map((a) => <Row key={a.champion} name={a.champion} why={why(a)} planned={wish!.planned.includes(a.champion)} onPlace={take} />)}
                        {!query.loading && wish!.own.filter((c) => !ours.some((a) => a.champion === c)).map((c) => (
                          <Row key={c} name={c} why={leftOut(c) || 'Suits no role that’s still open'} own planned onPlace={take} />
                        ))}
                      </ol>
                    </>
                  ) : !theirs && (
                    <>
                      {!alone && !series.games.some((g) => stepsOf(meta, g).some((s, i) => s.who === 'them' && i < g.steps.length)) && (
                        <p className="offer"><button type="button" className="main" onClick={() => rehearse(true)}>Let the app play {them.name}</button> or enter what they do:</p>
                      )}
                      <p className="hint">What they’re most likely to {turn.action}. Click what they did, or type it below.</p>
                      <ol className="options">
                        {advice.predicted.map((a) => <Row key={a.champion} name={a.champion} why={why(a)} onPlace={take}><Stroke value={a.probability!} /></Row>)}
                      </ol>
                    </>
                  )}
                  <p className="else">
                    {!theirs && !auto && turn.action === 'ban' && <button type="button" className="plain" onClick={() => place('')}>No ban</button>}
                    {alone && !theirs && !auto && fixing === null && <button type="button" className="plain" onClick={() => setUntil(n)}>Finish this draft for us</button>}
                    {auto && <button type="button" onClick={() => setUntil(0)}>Stop here</button>}
                  </p>
                </>
              )}
            </section>
            {bench('blue')}
            {bench('red')}
          </div>
        )}
      </Fresh>
      <p className="sr" role="status">{news.length > 0 && did(news[news.length - 1].action, [news[news.length - 1].champion])}</p>
      {turn && (
        <div className="shelf" inert={theirs}>
          <Tray key={n} gone={gone} locked={locked.length} later={later.length} label={`${turn.who === 'us' || theirs ? 'Our' : `${them.name}’s`} ${turn.action}`} onPlace={place} at={at} />
        </div>
      )}
    </>
  )
}

/** Whom we go after. It's the plan's one question, and the coach can change the answer without leaving the draft. */
function Goal({ aim, pools, waiting, left }: { aim: Aim | null; pools: PoolRow[]; waiting: boolean; left?: number }) {
  const { series, dispatch } = useApp()
  const row = pools.find((r) => r.role === aim?.role)
  const single = series.bestOf === 1
  return (
    <p className="goal">
      {single ? 'Push' : 'Run'}{' '}
      <select aria-label="Whom we go after" value={aim?.role ?? ''} onChange={(e) => dispatch({ type: 'target', target: e.target.value ? { role: e.target.value as Role, strength: aim?.strength ?? 'lean' } : null })}>
        <option value="">{waiting ? 'whoever is easiest' : 'nobody'}</option>
        {pools.map((r) => <option key={r.role} value={r.role} disabled={!r.champions.length}>{r.player}{r.champions.length ? '' : ', pool unknown'}</option>)}
      </select>{' '}
      {single ? 'off their champions' : 'out of champions'}
      {row && <small data-tip="Comfort champions&#10;Three or more stage games">{left} of {row.champions.length} comfort champions left</small>}
    </p>
  )
}

/** The line over our suggestions: what the numbers are, or why there are none. `theirs`: the target's champions we list, `could`:
 *  every champion that still suits somebody. `numbers`: they are there or on their way. */
function about(action: Kind, n: number, plan: PlanData | undefined, target: PoolRow | undefined, wish: Wish, theirs: Advice[], could: Advice[], gone: Set<string>, seated: boolean, numbers: boolean) {
  const name = target?.player, done = and(wish.done)
  if (!plan || !target?.champions.length) return 'Suggestions, from what we play and what they’d take next.'
  if (theirs.length) {
    const missing = action === 'pick' && wish.take.find((c) => !theirs.some((a) => a.champion === c))
    const next = missing ? `${missing} ${gone.has(missing) ? 'is gone' : 'suits no role we still need'}, so take ${theirs.length > 1 ? 'the best of the others' : 'the next one'}. ` : ''
    return next + (numbers ? `How often ${name} would be off their comfort champions in ${gameRange(plan.late)} if we ${action === 'pick' ? 'take' : 'ban'}` : `${name}’s champions first, then what’s good for this game.`)
  }
  if (action === 'pick') {
    if (done) return `That’s ${done} gone for ${name}. Our other picks are for this game.`
    if (could.some((a) => wish.theirs.includes(a.champion))) return `Our own plan leaves us none of ${name}’s champions in this game.`
    return `Nobody of ours who still needs a champion plays one of ${name}’s, so choose what’s good for this game.`
  }
  if (n < plan.late[0]) return `A ban only lasts for one game, so use it on what they’d take in this one. From game ${plan.late[0]} on, bans help against ${name} too.`
  if (seated) return `${name} has a champion already, so this ban is for their teammates.`
  return done ? `That’s ${done} banned for ${name}. Our other bans are for this game.` : `${name} has no comfort champion left that we’d have to ban.`
}

/** What one of the target's champions does to the late games. The others are compared with the first. */
function Outcome({ effect, first, looking }: { effect?: Effect; first: boolean; looking: boolean }) {
  if (!effect) return <span className="same wait">{first && looking && 'Playing it out'}</span>
  if (first || (!effect.same && effect.clear)) return <Stroke value={effect.off} />
  return <span className="same">{effect.same ? 'Just as good' : 'Hardly helps'}</span>
}

/** One suggestion. Clicking it is doing it. `own`: the coach has put it in the plan. `unsure`: its place in the list may still change. */
function Row({ name, why, own, planned, unsure, onPlace, children }: {
  name: string
  why: string
  own?: boolean
  planned?: boolean
  unsure?: boolean
  onPlace: (champion: string) => void
  children?: ReactNode
}) {
  return (
    <li inert={unsure}>
      <button type="button" onClick={() => onPlace(name)}>
        <Magnet name={name} size={42} planned={own} tip="" />
        <span><b>{name}</b><small><span>{why}</span>{planned && <em>In the plan</em>}</small></span>
        {children}
      </button>
    </li>
  )
}

/** One team: who is on what, and what the others have left. When the step is about their champions, a click on one does it. */
function Bench({ who, name, side, rows, roles, aimed, verb, onPlace }: {
  who: Who
  name: string
  side: Side
  rows: PoolRow[]
  roles: Record<string, Role>
  aimed?: Role // the player we go after
  verb?: Kind
  onPlace: (champion: string) => void
}) {
  const { series, editPlayer } = useApp()
  const team = who === 'us' ? series.us : series.them
  return (
    <section className="bench">
      <h2><i className={`side ${side}`} />{name}</h2>
      <ul>
        {rows.map((row) => {
          const picked = Object.keys(roles).find((c) => roles[c] === row.role)
          const entry = row.champions.find((c) => c.champion === picked)
          const left = row.champions.filter((c) => !c.gone)
          const target = row.role === aimed
          return (
            <li key={row.role} data-target={target || undefined}>
              <div>
                <button type="button" className="name" onClick={() => editPlayer(team, row.role)} data-tip="Edit what they can play">{row.player ?? 'Nobody yet'}</button>
                <small>{roleName[row.role]}{!picked && row.champions.length > 0 && `, ${left.length} left`}</small>
              </div>
              {picked ? (
                <div className="picked"><Magnet name={picked} size={44} tip="" /><span><b>{picked}</b><small>{entry ? (entry.games ? plural(entry.games, 'stage game') : 'Added by you') : row.champions.length ? 'Off comfort' : 'Pool unknown'}</small></span></div>
              ) : row.champions.length ? (
                <div className="pool">
                  {(target ? row.champions : left).map((c) => ( // for the one we go after, also what is gone already
                    <Magnet key={c.champion} name={c.champion} size={26} gone={c.gone} onClick={verb && !c.gone ? () => onPlace(c.champion) : undefined}
                      tip={`${c.champion}\n${c.games ? plural(c.games, 'stage game') : 'Added by you'}${verb && !c.gone ? `\nClick to ${verb} it` : ''}`} />
                  ))}
                  {!left.length && !target && <small>No comfort champion left</small>}
                </div>
              ) : <small>Pool unknown</small>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Every champion, on the ledge under the board. Type three letters and press Enter. */
function Tray({ gone, locked, later, label, onPlace, at }: { gone: Set<string>; locked: number; later: number; label: string; onPlace: (champion: string) => void; at: number }) {
  const all = useChampions()
  const [typed, setTyped] = useState('')
  const [role, setRole] = useState<Role | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (matchMedia('(pointer: fine)').matches) input.current?.focus({ preventScroll: true })
  }, [at])
  const shown = typed ? search(all, typed) : role ? all.filter((c) => (c.roles?.[role] ?? 0) >= 0.15) : all
  const first = shown.find((c) => !gone.has(c.name))
  const place = (name: string) => {
    onPlace(name)
    setTyped('')
  }
  const filter = (r: Role | null) => {
    setRole(r)
    setTyped('')
  }
  return (
    <section className="tray" aria-label="All champions">
      <div>
        <input ref={input} type="search" value={typed} placeholder={`${label}: type a name, press Enter`} aria-label={`${label}: champion name`}
          onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && typed && first && place(first.name)} />
        <Choice<Role | null> label="Role" hideLabel value={role} options={[[null, 'All roles'], ...ROLES.map((r): [Role, string] => [r, roleName[r]])]} onChange={filter} />
        {locked > 0 && <small>{locked} champions are gone from earlier games.</small>}
        {later > 0 && <small>{later} are picked in later games.</small>}
        <DisabledHere />
      </div>
      <ul>
        {shown.map((c) => (
          <li key={c.name}><Magnet name={c.name} size={42} gone={gone.has(c.name)} disabled={gone.has(c.name)} planned={!!typed && c === first} onClick={() => place(c.name)} /></li>
        ))}
        {!shown.length && <li className="empty">No champion matches “{typed}”.</li>}
      </ul>
    </section>
  )
}
