import { useEffect, useRef, useState } from 'react'
import { useQuery, type Level, type Role } from '../lib/api'
import { plural } from '../lib/format'
import { search } from '../lib/search'
import { lineupOf, useApp } from '../lib/series'
import { either } from '../lib/share'
import { ChampionPicker, Choice } from './controls'
import { Magnet } from './Magnet'

interface Stage { usual: Role | null; roles: Role[]; stage_games: number; last_team: string | null; champions: { champion: string; games: number; wins: number }[] }

const LEVELS: [Level, string][] = [['main', 'Main'], ['ready', 'Ready'], ['off', 'Won’t play']]

/** Change who plays a role, and what they can play. The match data can't know about scrims, a coach does. */
export function PlayerDialog({ team: teamId, role, onClose }: { team: string; role: Role; onClose: () => void }) {
  const { meta, series, edits, dispatch, pastePools } = useApp()
  const dialog = useRef<HTMLDialogElement>(null)
  const team = meta.teams.find((t) => t.id === teamId)!
  const player = lineupOf(meta, edits, team)[role]
  const changed = !!edits.lineups[teamId]?.[role]
  const levels = (player && edits.pools[player.id]) || {}
  const { data: stage } = useQuery<Stage>(player ? `/api/players/${encodeURIComponent(player.id)}` : null)
  const [name, setName] = useState('')
  useEffect(() => dialog.current?.showModal(), [])

  const swapped = !!stage?.usual && !stage.roles.includes(role)
  const fromStage = swapped ? [] : (stage?.champions ?? [])
  const added = Object.keys(levels).filter((c) => !fromStage.some((x) => x.champion === c))
  const rows = [...added.map((champion) => ({ champion, games: 0 })), ...fromStage]
  const comfort = rows.filter(({ champion, games }) => (levels[champion] ? levels[champion] !== 'off' : games >= meta.comfort_games)).length
  const people = search(meta.players, name).slice(0, 5)
  const nobodys = added.filter((c) => levels[c] !== 'off' && !meta.champions.find((x) => x.name === c)?.games) // not on stage, by anyone
  const replace = (id: string) => {
    dispatch({ type: 'lineup', team: teamId, role, player: id === team.lineup[role]?.id ? null : id })
    setName('')
  }
  return (
    <dialog ref={dialog} className="player" onClose={onClose} onClick={(e) => e.target === dialog.current && dialog.current.close()} aria-labelledby="player-name">
      <div className="player-body">
        <header>
          <div>
            <h2 id="player-name">{player?.name ?? 'Nobody yet'}</h2>
            <p>{team.name}, {role}. {stage && (stage.stage_games
              ? `${plural(stage.stage_games, 'stage game')} in the data${stage.last_team && stage.last_team !== team.name ? `, last with ${stage.last_team}` : ''}.`
              : 'No stage games in the data.')}</p>
          </div>
          <button type="button" className="plain" onClick={() => dialog.current?.close()}>Done</button>
        </header>

        <section>
          <label htmlFor="replace">Someone else is playing {role}</label>
          <input id="replace" type="search" placeholder="Player name" value={name} onChange={(e) => setName(e.target.value)} />
          {name && (
            <ul className="people">
              {people.map((p) => <li key={p.id}><button type="button" onClick={() => replace(p.id)}><b>{p.name}</b> {p.role}, {p.team}, {plural(p.games, 'game')}</button></li>)}
              <li><button type="button" onClick={() => replace(`new:${name.trim()}`)}><b>{name.trim()}</b> as a new player</button></li>
            </ul>
          )}
          {changed && <button type="button" className="plain" onClick={() => dispatch({ type: 'lineup', team: teamId, role, player: null })}>Go back to {team.lineup[role]?.name ?? 'the reported player'}</button>}
        </section>

        {player && (
          <section>
            <h3>What {player.name} can play</h3>
            <p>
              {swapped && `The ${plural(stage!.stage_games, 'stage game')} in the data ${stage!.stage_games === 1 ? 'was' : 'were'} at ${stage!.usual}, so nothing counts at ${role} until you add it. `}
              Champions with {meta.comfort_games} or more stage games count as comfort champions, and so does anything you mark as main or ready.
            </p>
            <ChampionPicker all label="Add a champion" exclude={new Set(Object.keys(levels))} onPick={(champion) => dispatch({ type: 'pool', player: player.id, champion, level: 'ready' })} />
            <button type="button" className="plain" onClick={() => { dialog.current?.close(); pastePools({ team: teamId, role }) }}>Paste a list or a spreadsheet</button>
            {nobodys.length > 0 && (
              <p className="hint">
                Nobody has played {either(nobodys)} on stage in the data. The plan takes your word that {nobodys.length > 1 ? 'they’re comfort champions' : 'it’s a comfort champion'}, but
                simulated drafts rarely go for {nobodys.length > 1 ? 'them' : 'it'}{teamId === series.us && `, so put ${nobodys.length > 1 ? 'one' : 'it'} in the plan for the game you want it in`}.
              </p>
            )}
            <ul className="levels">
              {rows.map(({ champion, games }) => (
                <li key={champion} data-off={levels[champion] === 'off' || undefined}>
                  <Magnet name={champion} size={32} tip="" gone={edits.disabled?.includes(champion)} />
                  <span><b>{champion}</b><small>{games ? plural(games, 'stage game') : 'Added by you'}{edits.disabled?.includes(champion) && ', disabled'}</small></span>
                  <Choice<Level | null> label={`${champion} for ${player.name}`} hideLabel value={levels[champion] ?? null}
                    options={games ? [[null, 'From data'], ...LEVELS] : LEVELS} onChange={(level) => dispatch({ type: 'pool', player: player.id, champion, level })} />
                  {!games && <button type="button" className="plain" aria-label={`Remove ${champion}`} onClick={() => dispatch({ type: 'pool', player: player.id, champion, level: null })}>Remove</button>}
                </li>
              ))}
            </ul>
            {!rows.length && stage && <p className="empty">Nothing here yet. Add the champions {player.name} plays in scrims or solo queue.</p>}
            {comfort > 0 && comfort < 6 && (
              <p className="hint">That’s {plural(comfort, 'comfort champion')}. Add everything {player.name} can play: with a short list, the plan expects them to be off it often.</p>
            )}
            {Object.keys(levels).length > 0 && <button type="button" className="plain" onClick={() => dispatch({ type: 'resetPool', player: player.id })}>Undo all my changes to {player.name}</button>}
          </section>
        )}
        <p className="hint">Your changes stay in this browser and are used everywhere: the plan, the draft and the report.</p>
      </div>
    </dialog>
  )
}
