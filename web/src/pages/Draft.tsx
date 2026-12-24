import { useEffect, useMemo, useRef, useState } from 'react'
import { ROLES, useQuery, type Advice, type Champion, type DraftAdvice, type PlanData, type PoolRow, type Role, type Side } from '../lib/api'
import { pct, plural, roleName } from '../lib/format'
import { useNewChampions } from '../lib/portraits'
import { search } from '../lib/search'
import { aimOf, bansBefore, isDone, lockedBefore, planRequest, playedGames, stepsOf, useApp } from '../lib/series'
import { Choice, Fresh, Stroke } from '../parts/controls'
import { Lanes } from '../parts/Lanes'
import { Magnet } from '../parts/Magnet'

export function Draft() {
  const { meta, series, edits, us, them, dispatch } = useApp()
  const [chosen, setChosen] = useState<number | null>(null)
  const [fixing, setFixing] = useState<number | null>(null) // a step being replaced
  const upNext = Math.min(playedGames(series) + 1, series.bestOf)
  const n = Math.min(chosen ?? upNext, series.bestOf)
  const game = series.games[n - 1]
  const steps = stepsOf(meta, game)
  const at = fixing ?? game.steps.length
  const turn = at < 20 ? steps[at] : null
  const locked = useMemo(() => lockedBefore(meta, series, n), [meta, series, n])
  const gone = useMemo(() => new Set([...locked, ...game.steps.filter((c, i) => c && i !== fixing)]), [locked, game, fixing])

  const planned = turn?.who === 'us' ? (series.wants[n]?.[turn.action] ?? []).filter((c) => !gone.has(c)) : []
  const query = useQuery<DraftAdvice>('/api/draft', {
    us: series.us, them: series.them, us_side: game.usSide, first_side: steps[0].side, locked, bans_before: bansBefore(meta, series, n), planned, edits,
    actions: game.steps.slice(0, at).map((champion, i) => ({ action: steps[i].action, side: steps[i].side, champion })),
  })
  const advice = query.data
  const over = playedGames(series) >= series.bestOf
  const { data: plan } = useQuery<PlanData>(over ? null : '/api/plan', useMemo(() => planRequest(meta, series, edits), [meta, series, edits]))
  const aim = plan ? aimOf(series, plan) : null

  const show = (g: number) => {
    setChosen(g)
    setFixing(null)
  }
  const clear = () => {
    dispatch({ type: 'clear', game: n })
    show(n)
  }
  const place = (champion: string) => {
    dispatch({ type: 'place', game: n, at, champion })
    setChosen(n)
    setFixing(null)
  }
  const names = { [game.usSide]: us.name, [game.usSide === 'blue' ? 'red' : 'blue']: them.name } as Record<Side, string>
  const left = game.usSide === 'blue' ? 'us' : 'them'
  return (
    <>
      <header className="draft-head">
        <h1>Game {n}</h1>
        <Choice<number> label="Game" hideLabel value={n} onChange={show}
          options={Array.from({ length: series.bestOf }, (_, i) => [i + 1, isDone(series.games[i]) ? `${i + 1} done` : `${i + 1}`])} />
        <Choice<Side> label="We’re on" value={game.usSide} options={[['blue', 'Blue'], ['red', 'Red']]} onChange={(usSide) => dispatch({ type: 'setup', game: n, usSide })} />
        <Choice<boolean> label="First pick" value={game.usFirst ?? true} options={[[true, 'Us'], [false, 'Them']]} onChange={(usFirst) => dispatch({ type: 'setup', game: n, usFirst })} />
        <div className="files">
          <button type="button" disabled={!game.steps.length} onClick={() => (fixing === null ? dispatch({ type: 'undo', game: n }) : setFixing(null))}>{fixing === null ? 'Undo' : 'Keep it as it was'}</button>
          <button type="button" disabled={!game.steps.length} onClick={clear}>Clear game {n}</button>
          <a href="#/draft/follow" data-tip="Watch a series&#10;It drafts itself from the match feed">Watch a series</a>
        </div>
      </header>

      <Lanes names={names} current={at} onSelect={(i) => setFixing(i < game.steps.length ? i : null)}
        steps={steps.map((s, i) => ({ ...s, champion: game.steps[i], tip: `${game.steps[i] || 'No ban'}\nClick to change it` }))} />

      <Fresh query={query}>
        {advice && (
          <div className="room">
            <Bench who={left} name={names.blue} side="blue" rows={advice.pools[left]} roles={advice.roles.blue} />
            <section className="turn">
              {turn ? (
                <>
                  <h2>{turn.who === 'us' ? `Our ${turn.action}` : `${them.name} ${turn.action === 'pick' ? 'picks' : 'bans'}`}</h2>
                  <p className="hint">
                    {fixing !== null ? `Changing step ${at + 1}. ` : ''}
                    {turn.who === 'us' ? 'Suggestions, from what we play and what they’d take next.' : 'What they’re most likely to do. Click what they did.'}
                  </p>
                  <Options advice={advice} ours={turn.who === 'us'} planned={planned}
                    drain={aim && { role: aim.role, row: advice.pools.them.find((r) => r.role === aim.role)! }} onPlace={place} />
                  {turn.action === 'ban' && <button type="button" className="plain" onClick={() => place('')}>No ban</button>}
                  {turn.who === 'us' && advice.predicted.length > 0 && (
                    <div className="gains">
                      <p>If we leave them, {them.name} most likely take</p>
                      {advice.predicted.map((a) => <Magnet key={a.champion} name={a.champion} size={36} tip={`${a.champion} ${pct(a.probability!)}\n${why(a)}`} />)}
                    </div>
                  )}
                </>
              ) : (
                <>
                  <h2>Game {n} is in</h2>
                  <p>{n < series.bestOf ? `These ten champions are gone from game ${n + 1} on. The plan now starts from what’s left.` : 'That was the last game of the series.'}</p>
                  {n < series.bestOf && <button type="button" className="main" onClick={() => show(n + 1)}>Draft game {n + 1}</button>}
                  <p><a href="#/plan">See the updated plan</a></p>
                </>
              )}
            </section>
            <Bench who={left === 'us' ? 'them' : 'us'} name={names.red} side="red" rows={advice.pools[left === 'us' ? 'them' : 'us']} roles={advice.roles.red} />
          </div>
        )}
      </Fresh>
      {turn && <Tray key={n} gone={gone} locked={locked.length} label={`${turn.who === 'us' ? 'Our' : `${them.name}’s`} ${turn.action}`} onPlace={place} at={at} />}
    </>
  )
}

const why = (a: Advice) =>
  a.player_games ? `${a.player}, ${plural(a.player_games, 'stage game')}` : a.added ? `${a.player}, added by you` : `New for ${a.player}`

function Options({ advice, ours, planned, drain, onPlace }: {
  advice: DraftAdvice
  ours: boolean
  planned: string[]
  drain: { role: Role; row: PoolRow } | null
  onPlace: (champion: string) => void
}) {
  const rows = ours ? advice.suggested : advice.predicted
  const pool = new Set(ours && drain ? drain.row.champions.map((c) => c.champion) : [])
  const extra = planned.filter((c) => !rows.some((a) => a.champion === c))
  return (
    <ol className="options" data-ours={ours || undefined}>
      {ours && <li className="options-head" aria-hidden="true"><span>We’d take it</span><span>They’d take it</span></li>}
      {extra.map((c) => (
        <li key={c}>
          <button type="button" onClick={() => onPlace(c)}>
            <Magnet name={c} size={42} planned tip="" />
            <span><b>{c}</b><small><em>In the plan</em></small></span>
          </button>
        </li>
      ))}
      {rows.map((a) => (
        <li key={a.champion}>
          <button type="button" onClick={() => onPlace(a.champion)}>
            <Magnet name={a.champion} size={42} planned={planned.includes(a.champion)} tip="" />
            <span>
              <b>{a.champion}</b>
              <small><span>{why(a)}</span>{planned.includes(a.champion) && <em>In the plan</em>}{pool.has(a.champion) && <em>From {drain!.row.player}’s pool</em>}</small>
            </span>
            {ours ? <><span className="figure">{pct(a.ours!)}</span><span className="figure">{pct(a.theirs!)}</span></> : <Stroke value={a.probability!} />}
          </button>
        </li>
      ))}
    </ol>
  )
}

/** One team: who is on what, and what the others have left. */
function Bench({ who, name, side, rows, roles }: { who: 'us' | 'them'; name: string; side: Side; rows: PoolRow[]; roles: Record<string, Role> }) {
  const { series, editPlayer } = useApp()
  const team = who === 'us' ? series.us : series.them
  return (
    <section className="bench">
      <h2><i className={`side ${side}`} />{name}</h2>
      <ul>
        {rows.map((row) => {
          const picked = Object.keys(roles).find((c) => roles[c] === row.role)
          const entry = row.champions.find((c) => c.champion === picked)
          const left = row.champions.filter((c) => !c.gone).length
          return (
            <li key={row.role}>
              <div>
                <button type="button" className="name" onClick={() => editPlayer(team, row.role)} data-tip="Edit what they can play">{row.player ?? 'Nobody yet'}</button>
                <small>{roleName[row.role]}{!picked && row.champions.length > 0 && `, ${left} left`}</small>
              </div>
              {picked ? (
                <div className="picked"><Magnet name={picked} size={44} tip="" /><span><b>{picked}</b><small>{entry ? (entry.games ? plural(entry.games, 'stage game') : 'Added by you') : row.champions.length ? 'Off comfort' : 'Pool unknown'}</small></span></div>
              ) : row.champions.length ? (
                <div className="pool">{row.champions.map((c) => <Magnet key={c.champion} name={c.champion} size={26} gone={c.gone} tip={`${c.champion}\n${c.games ? plural(c.games, 'stage game') : 'Added by you'}`} />)}</div>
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
