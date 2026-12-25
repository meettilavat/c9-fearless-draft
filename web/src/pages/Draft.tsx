import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from 'react'
import { ROLES, useQuery, type Advice, type Champion, type DraftAdvice, type Kind, type PlanData, type PoolRow, type Role, type Side, type Who } from '../lib/api'
import { gameRange, plural, roleName } from '../lib/format'
import { choices, lastChoice, lateGames, room, useAhead, type Option } from '../lib/lookahead'
import { useNewChampions } from '../lib/portraits'
import { search } from '../lib/search'
import { aimOf, bansBefore, isDone, lockedBefore, picksOf, planRequest, playedGames, stepsOf, useApp, type Aim, type BestOf } from '../lib/series'
import { and } from '../lib/share'
import { vars } from '../lib/style'
import { Done, Final } from '../parts/AfterDraft'
import { Choice, Fresh, Stroke } from '../parts/controls'
import { Lanes } from '../parts/Lanes'
import { Magnet } from '../parts/Magnet'

const PAUSE = 750, QUICK = 260 // how long a step takes that goes by itself, so it can be followed
const READ = 3000 // and how long the review of a game stays when the whole series does

type Reply = DraftAdvice & { reply?: string } // reply: what the other team does, when it drafts by itself

export function Draft() {
  const { meta, series, edits, us, them, dispatch } = useApp()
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
  const gone = useMemo(() => new Set([...locked, ...game.steps.filter((c, i) => c && i !== fixing)]), [locked, game, fixing])
  const alone = series.rehearsal !== undefined // the other team drafts by itself
  const theirs = alone && turn?.who === 'them' && fixing === null && n === upNext // and it's their turn

  const planned = turn?.who === 'us' ? (series.wants[n]?.[turn.action] ?? []).filter((c) => !gone.has(c)) : []
  const query = useQuery<Reply>('/api/draft', {
    us: series.us, them: series.them, us_side: game.usSide, first_side: steps[0].side, locked, bans_before: bansBefore(meta, series, n), planned, edits,
    actions: game.steps.slice(0, at).map((champion, i) => ({ action: steps[i].action, side: steps[i].side, champion })),
    ...(theirs && { seed: series.rehearsal }),
  })
  const advice = query.data

  // The plan says whom to go after, until the coach or the first step settles that. From then on it's the same player to the end.
  const { data: plan } = useQuery<PlanData>(series.target === 'best' && !over ? '/api/plan' : null, useMemo(() => planRequest(meta, series, edits), [meta, series, edits]))
  const aim = series.target !== 'best' ? series.target : plan ? aimOf(series, plan) : null
  const begun = series.games.some((g) => g.steps.length)
  useEffect(() => {
    if (series.target === 'best' && aim && begun) dispatch({ type: 'target', target: aim })
  }, [series.target, aim, begun, dispatch])

  // Our turn: what each of the target's champions does to them later on, then what is good for this game.
  const { ahead, loading: looking } = useAhead(aim, n, at, turn?.who === 'us')
  const target = aim ? advice?.pools.them.find((r) => r.role === aim.role) : undefined
  const seated = (who: Who, role?: Role) => Object.values(advice?.roles[(who === 'us') === (game.usSide === 'blue') ? 'blue' : 'red'] ?? {}).some((r) => r === role)
  const took = picksOf(meta, { ...game, steps: game.steps.slice(0, at) }, 'us').filter((c) => target?.champions.some((x) => x.champion === c))
  const settled = turn?.action === 'ban' ? seated('them', aim?.role) : took.length > 0 || seated('us', aim?.role)
  const rows = turn?.who === 'us' ? room(turn.action, n, series.bestOf, target, settled) : 0
  const ours = choices(advice?.suggested ?? [], ahead, target, rows)
  const best = ours.helps[0]?.champion ?? ours.today[0]?.champion

  const show = (g: number) => {
    setChosen(g)
    setFixing(null)
  }
  const step = (champion: string) => {
    dispatch({ type: 'place', game: n, at, champion })
    show(n) // stay with this game when its last step falls
  }
  const place = (champion: string) => {
    step(champion)
    setSetting(false)
  }
  const goOn = () => {
    if (alone && series.games[n].usFirst === null) dispatch({ type: 'setup', game: n + 1, usFirst: !(game.usFirst ?? true) })
    show(n + 1)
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
  const auto = alone && n <= until && fixing === null
  const next = query.loading ? undefined : theirs ? advice?.reply : auto && turn?.who === 'us' && !looking ? best : undefined
  const stepOn = useEffectEvent(step)
  useEffect(() => {
    if (!next) return
    const timer = setTimeout(() => stepOn(next), auto ? QUICK : PAUSE)
    return () => clearTimeout(timer)
  }, [next, n, at, auto])
  const turning = !turn && auto && n < until
  const turnOver = useEffectEvent(goOn)
  useEffect(() => {
    if (!turning) return
    const timer = setTimeout(turnOver, READ)
    return () => clearTimeout(timer)
  }, [turning])

  // Keys 1 to 5 take what the list shows there, as long as nothing is typed.
  const list = theirs || !turn ? [] : turn.who === 'us' ? [...ours.helps, ...ours.today] : (advice?.predicted ?? [])
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    const field = e.target instanceof HTMLElement ? e.target : null
    const choice = /^[1-9]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey ? list[+e.key - 1] : undefined
    if (!choice || field?.closest('dialog, select') || (field instanceof HTMLInputElement && field.type === 'search' && field.value)) return
    e.preventDefault()
    place(choice.champion)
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
  const whose = !turn || theirs ? null : (turn.action === 'pick') === (turn.who === 'us') ? 'us' : 'them' // whose champions this step is about
  const bench = (side: Side) => {
    const who = (side === 'blue') === (game.usSide === 'blue') ? 'us' : 'them'
    return advice && (
      <Bench who={who} name={names[side]} side={side} rows={advice.pools[who]} roles={advice.roles[side]} aimed={who === 'them' ? aim?.role : undefined}
        verb={whose === who ? turn?.action : undefined} onPlace={place} />
    )
  }
  return (
    <>
      <header className="draft-head">
        <h1>Game {n}</h1>
        <Choice<number> label="Game" hideLabel value={n} onChange={show}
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
        <Goal aim={aim} pools={advice?.pools.them ?? []} waiting={series.target === 'best' && !plan}
          left={target?.champions.filter((c) => (turn ? !c.gone : !picksOf(meta, game).includes(c.champion) && !locked.includes(c.champion))).length} />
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
                  onNext={n < series.bestOf ? goOn : undefined} onRest={alone && !turning && n < series.bestOf && n + 1 === upNext ? () => setUntil(series.bestOf) : undefined}
                  onStop={turning ? () => setUntil(0) : undefined} />
              ) : (
                <>
                  <h2>{turn.who === 'us' ? `Our ${turn.action}` : `${them.name} ${turn.action === 'pick' ? 'picks' : 'bans'}`}</h2>
                  {fixing !== null && <p className="news">Changing step {at + 1}.</p>}
                  {news.length > 0 && <p className="news">{did(news[news.length - 1].action, news.map((s) => s.champion))}</p>}
                  {turn.who === 'us' ? (
                    <>
                      <p className="hint">{about(turn.action, n, series.bestOf, target, took, settled, ahead ? ours.helps.length > 0 : rows > 0)}</p>
                      <ol className="options">
                        {!ahead && rows > 0 && <li className="ahead" aria-busy={looking} style={vars({ rows })}>Playing out the rest of the series</li>}
                        {ours.helps.map((o, i) => (
                          <Row key={o.champion} name={o.champion} why={turn.action === 'pick' ? whyTake(o) : `${target?.player}, ${plural(o.theirs, 'stage game')}`} planned={o.planned} onPlace={place}>
                            {i && o.same ? <span className="same">Just as good</span> : <Stroke value={o.off} />}
                          </Row>
                        ))}
                        {(ahead ? ours.helps.length : rows) > 0 && <li className="base"><span>None of theirs</span>{ahead?.base !== undefined && <Stroke value={ahead.base} />}</li>}
                        {ours.today.map((a) => <Row key={a.champion} name={a.champion} why={why(a)} planned={planned.includes(a.champion)} onPlace={place} />)}
                        {!looking && planned.filter((c) => !list.some((o) => o.champion === c)).map((c) => (
                          <Row key={c} name={c} why={meta.champions.some((m) => m.name === c) ? 'Suits no role that’s still open' : 'Not in the match data yet'} planned onPlace={place} />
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
                        {advice.predicted.map((a) => <Row key={a.champion} name={a.champion} why={why(a)} onPlace={place}><Stroke value={a.probability!} /></Row>)}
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
          <Tray key={n} gone={gone} locked={locked.length} label={`${turn.who === 'us' || theirs ? 'Our' : `${them.name}’s`} ${turn.action}`} onPlace={place} at={at} />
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
        <option value="">{waiting ? 'whoever it hurts most' : 'nobody'}</option>
        {pools.map((r) => <option key={r.role} value={r.role} disabled={!r.champions.length}>{r.player}{r.champions.length ? '' : ', pool unknown'}</option>)}
      </select>{' '}
      {single ? 'off their champions' : 'out of champions'}
      {row && <small data-tip="Comfort champions&#10;Three or more stage games">{left} of {row.champions.length} comfort champions left</small>}
    </p>
  )
}

/** The line over our suggestions: what the numbers are, or why there are none. */
function about(action: Kind, n: number, bestOf: BestOf, target: PoolRow | undefined, took: string[], settled: boolean, numbers: boolean) {
  const late = lateGames(bestOf), name = target?.player
  if (!target?.champions.length) return 'Suggestions, from what we play and what they’d take next.'
  if (numbers) return `How often ${name} would be off their comfort champions in ${gameRange(late.filter((g) => g >= n))} if we ${action === 'pick' ? 'take' : 'ban'}`
  if (action === 'ban' && n < late[0]) return `A ban only lasts for one game, so use it on what they’d take in this one. From game ${late[0]} on, bans help against ${name} too.`
  if (action === 'ban' && settled) return `${name} has a champion already, so this ban is for their teammates.`
  if (took.length) return `That’s ${and(took)} gone for ${name}. Our other picks are for this game.`
  return `Nothing we could ${action === 'pick' ? 'take' : 'ban'} here would change much for ${name}, so choose what’s good for this game.`
}

const why = (a: Advice) =>
  a.player_games ? `${a.player}, ${plural(a.player_games, 'stage game')}` : a.added ? `${a.player}, added by you` : `New for ${a.player}`
const whyTake = (o: Option) =>
  o.stage_games ? `${o.player}, ${plural(o.stage_games, 'stage game')}` : o.can ? `${o.player}, added by you` : o.can === null ? `We don’t know yet what ${o.player ?? 'our player'} plays` : `New for ${o.player}`

/** One suggestion. Clicking it is doing it. */
function Row({ name, why, planned, onPlace, children }: { name: string; why: string; planned?: boolean; onPlace: (champion: string) => void; children?: ReactNode }) {
  return (
    <li>
      <button type="button" onClick={() => onPlace(name)}>
        <Magnet name={name} size={42} planned={planned} tip="" />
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
function Tray({ gone, locked, label, onPlace, at }: { gone: Set<string>; locked: number; label: string; onPlace: (champion: string) => void; at: number }) {
  const { meta } = useApp()
  const unseen = useNewChampions(meta.champions)
  const [typed, setTyped] = useState('')
  const [role, setRole] = useState<Role | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (matchMedia('(pointer: fine)').matches) input.current?.focus({ preventScroll: true })
  }, [at])
  const all: { name: string; roles?: Champion['roles'] }[] = useMemo(() => [...meta.champions, ...unseen].sort((a, b) => a.name.localeCompare(b.name)), [meta, unseen])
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
