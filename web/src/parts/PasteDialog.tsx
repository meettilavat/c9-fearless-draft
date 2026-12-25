import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { ROLES, useQuery, type Level, type Role, type Who } from '../lib/api'
import { plural } from '../lib/format'
import { comfortOf, poolChanges, readPools, type Group, type Known, type Person, type Stage } from '../lib/pools'
import { useNewChampions } from '../lib/portraits'
import { lineupOf, useApp } from '../lib/series'
import { Choice } from './controls'
import { Magnet } from './Magnet'

const LEVELS: [Level, string][] = [['main', 'Main'], ['ready', 'Ready'], ['off', 'Won’t play']]
const MOST = 60_000 // characters. The pools of a whole league are about half of that
const some = (items: string[], most = 12) => items.slice(0, most).join(', ') + (items.length > most ? ` and ${items.length - most} more` : '')

/** Paste champion pools from a spreadsheet or a chat. It shows what it understood and what would change; nothing changes before that. */
export function PasteDialog({ from, onClose }: { from?: { team: string; role: Role }; onClose: () => void }) {
  const { meta, edits, us, them, dispatch } = useApp()
  const dialog = useRef<HTMLDialogElement>(null)
  const box = useRef<HTMLTextAreaElement>(null)
  const [text, setText] = useState('')
  const [home, setHome] = useState<Who>(from?.team === them.id ? 'them' : 'us') // whose top laner "Top" is
  const [levels, setLevels] = useState<Record<string, Level>>({}) // ratings the coach reads in another way
  const [chosen, setChosen] = useState<Record<string, string>>({}) // names only the coach knows -> player id, or '' to leave them out
  const [rest, setRest] = useState<'keep' | 'off'>('keep')
  const [stages, setStages] = useState<Record<string, Stage>>({})
  useEffect(() => {
    dialog.current?.showModal()
    box.current?.focus()
  }, [])

  const newer = useNewChampions(meta.champions)
  const known = useMemo<Known>(() => {
    const people = ([['us', us], ['them', them]] as const).flatMap(([who, team]) => {
      const lineup = lineupOf(meta, edits, team)
      return ROLES.flatMap((role): Person[] => (lineup[role] ? [{ ...lineup[role], role, who }] : []))
    })
    const here = new Set(people.map((p) => p.id))
    return {
      people, champions: meta.champions.map((c) => c.name), unseen: newer.map((c) => c.name),
      others: meta.players.filter((p) => !here.has(p.id)).map((p) => p.name), teams: { us: us.name, them: them.name },
    }
  }, [meta, edits, us, them, newer])
  const owner = known.people.find((p) => from && p.role === from.role && p.who === (from.team === them.id ? 'them' : 'us'))?.id ?? null
  const late = useDeferredValue(text), long = late.length > MOST
  const reading = useMemo(() => (late.trim() && !long ? readPools(late, known, { home, owner }) : null), [late, long, known, home, owner])

  const groups = reading?.groups ?? []
  const playerOf = (g: Group) => g.player ?? (g.other ? null : (chosen[g.key] ?? (groups.length === 1 ? owner : null))) // the only name there is must be the player it was opened for
  const levelOf = (rating: string | null) => levels[rating ?? ''] ?? reading?.ratings.find((r) => r.key === rating)?.level ?? 'ready'
  const wishes = new Map<string, Map<string, Level>>()
  for (const g of groups) {
    const player = playerOf(g)
    if (player) wishes.set(player, new Map([...(wishes.get(player) ?? []), ...g.champions.map((c) => [c.name, levelOf(c.rating)] as const)]))
  }
  const people = known.people.filter((p) => wishes.has(p.id))
  const waiting = people.some((p) => !stages[p.id])
  const changes = poolChanges(wishes, edits.pools, stages, meta.comfort_games, rest)
  const changed = waiting ? 0 : Object.keys(changes).length
  const unnamed = groups.filter((g) => !g.player && !g.other)
  const elsewhere = groups.filter((g) => g.other).map((g) => g.label)
  const ratings = LEVELS.flatMap(([level]) => reading?.ratings.filter((r) => r.level === level) ?? []) // best first
  const unrated = groups.some((g) => playerOf(g) && g.champions.some((c) => !c.rating))
  const onStage = useCallback((id: string, stage: Stage) => setStages((all) => ({ ...all, [id]: stage })), [])
  const apply = () => {
    dispatch({ type: 'paste', changes })
    dialog.current?.close()
  }

  return (
    <dialog ref={dialog} className="player paste" onClose={onClose} aria-labelledby="paste-title">
      <div className="player-body">
        <header>
          <div>
            <h2 id="paste-title">Paste champion pools</h2>
            <p>Copy cells from Google Sheets or Excel, or a list from a chat. Players can be in rows or in columns, with or without ratings.</p>
          </div>
        </header>

        <section>
          <label htmlFor="paste-box" className="sr">Champion pools</label>
          <textarea id="paste-box" ref={box} rows={7} spellCheck={false} wrap="off" value={text} onChange={(e) => setText(e.target.value)}
            placeholder={known.people.slice(0, 2).map((p, i) => [`${p.name}\t${['Jayce', 'Vi'][i]}\tmain`, `${p.name}\t${['Gnar', 'Zac'][i]}\tready`]).flat().join('\n')} />
          <div role="status">
            {long && <p>That’s too much for one paste. Try one team at a time.</p>}
            {reading && (
              <>
                <p><b>{groups.length ? `Read ${plural(groups.reduce((n, g) => n + g.champions.length, 0), 'champion')} for ${plural(groups.length, 'player')}.` : 'No champions found in this.'}</b></p>
                {reading.guesses.length > 0 && <p>Read {some(reading.guesses.map(([typed, name]) => `“${typed}” as ${name}`))}.</p>}
                {reading.lost.length > 0 && <p>Didn’t understand {some(reading.lost.map((t) => `“${t.length > 40 ? `${t.slice(0, 40)}…` : t}”`))}.</p>}
                {reading.unseen.length > 0 && <p>Nobody has played {some(reading.unseen)} on stage in the data, so the plan takes your word for {reading.unseen.length === 1 ? 'it' : 'them'}.</p>}
                {elsewhere.length > 0 && <p>Left out {some(elsewhere)}: not in either line-up.</p>}
              </>
            )}
          </div>
        </section>

        {reading?.roles && (
          <section>
            <Choice<Who> label="The roles are for" value={home} options={[['us', us.name], ['them', them.name]]} onChange={setHome} />
          </section>
        )}
        {unnamed.length > 0 && (
          <section>
            <h3>Who is this?</h3>
            <ul className="who-is">
              {unnamed.map((g) => (
                <li key={g.key}>
                  <label>
                    <span><b>{g.label || 'No name'}</b><small>{some(g.champions.map((c) => c.name), 4)}</small></span>
                    <select value={playerOf(g) ?? ''} onChange={(e) => setChosen({ ...chosen, [g.key]: e.target.value })}>
                      <option value="">Leave out</option>
                      {([['us', us], ['them', them]] as const).map(([who, team]) => (
                        <optgroup key={who} label={team.name}>{known.people.filter((p) => p.who === who).map((p) => <option key={p.role} value={p.id}>{p.name}, {p.role}</option>)}</optgroup>
                      ))}
                    </select>
                  </label>
                </li>
              ))}
            </ul>
          </section>
        )}

        {people.length > 0 && (
          <section>
            <h3>What the ratings mean</h3>
            <div className="ratings">
              {ratings.map(({ key, shown }) => <Choice<Level> key={key} label={shown} value={levelOf(key)} options={LEVELS} onChange={(level) => setLevels({ ...levels, [key]: level })} />)}
              {unrated && <Choice<Level> label="No rating" value={levelOf(null)} options={LEVELS} onChange={(level) => setLevels({ ...levels, '': level })} />}
            </div>
            <p className="hint">Main and ready both count as comfort champions. A main counts for more.</p>
          </section>
        )}
        {people.length > 0 && (
          <section aria-busy={waiting}>
            <h3>What will change</h3>
            <Choice<'keep' | 'off'> label="Champions that aren’t in the paste" value={rest} options={[['keep', 'Keep as they are'], ['off', 'Won’t play']]} onChange={setRest} />
            {people.map((p) => <Preview key={p.id} person={p} stage={stages[p.id]} wish={wishes.get(p.id)!} changes={changes[p.id] ?? {}} onStage={onStage} />)}
          </section>
        )}
        <footer>
          <button type="button" className="main" disabled={!changed} onClick={apply}>
            {changed ? `Change ${plural(changed, 'pool')}` : waiting ? 'Looking up stage games' : 'Nothing to change'}
          </button>
          <button type="button" onClick={() => dialog.current?.close()}>Cancel</button>
        </footer>
      </div>
    </dialog>
  )
}

interface StageGames { roles: Role[]; champions: { champion: string; games: number }[] }

/** What the paste does to one player's pool, champion by champion. */
function Preview({ person, stage, wish, changes, onStage }: {
  person: Person
  stage?: Stage
  wish: Map<string, Level>
  changes: Record<string, Level | null>
  onStage: (id: string, stage: Stage) => void
}) {
  const { meta, edits } = useApp()
  const { data, error } = useQuery<StageGames>(`/api/players/${encodeURIComponent(person.id)}`)
  useEffect(() => {
    // stage games in another role don't count here, as everywhere else in the app
    if (data) onStage(person.id, data.roles.length && !data.roles.includes(person.role) ? {} : Object.fromEntries(data.champions.map((c) => [c.champion, c.games])))
  }, [data, person, onStage])
  if (!stage) return <p className={error ? 'problem' : 'empty'} role={error ? 'alert' : undefined}>{error ?? `Looking up ${person.name}’s stage games`}</p>
  const now = edits.pools[person.id], before = comfortOf(now, stage, meta.comfort_games).length
  const after = comfortOf({ ...now, ...changes }, stage, meta.comfort_games).length
  const rows: [string, string[]][] = [
    ...LEVELS.map(([level, label]): [string, string[]] => [label, Object.keys(changes).filter((c) => changes[c] === level)]),
    ['Taken out', Object.keys(changes).filter((c) => !changes[c])],
    ['No change', [...wish.keys()].filter((c) => !(c in changes))],
  ]
  return (
    <div className="preview">
      <h4>{person.name}, {person.role}<small>{plural(after, 'comfort champion')}{after !== before && `, was ${before}`}</small></h4>
      <dl>
        {rows.map(([label, champions]) => champions.length > 0 && (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{champions.map((c) => <span key={c}><Magnet name={c} size={22} tip="" />{c}</span>)}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
