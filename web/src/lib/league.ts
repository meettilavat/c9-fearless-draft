/** The whole league at a glance. A row is what the Plan page would say about that opponent, so the two always agree. */
import { useEffect, useState } from 'react'
import { load, type Edits, type Role } from './api'
import { useApp, type BestOf } from './series'

export interface Rival { id: string; name: string }
export interface Exposure { role: Role; player: string; normal: number; lean: number } // how often they're off comfort late
export interface Row {
  team: Rival
  late: number[]
  runs: number
  targets: Exposure[] // the best one to go after comes first
  take: string[] // that player's champions to take, one per game
  unknown: { role: Role; player: string | null }[]
}
export interface Board {
  league: string
  season: string | null // the season whose line-ups were reported, such as "LCS 2027"
  teams: Rival[]
  rows: Record<string, Row>
  ours: { opponents: number; players: (Exposure & { named: number })[] } | null // named: how many teams would go after them
}

const boards = new Map<string, Board>() // as far as they have got, for a coach who leaves the page and comes back

/** Asks for one thing at a time, the most useful first, and hands over the board after every answer. A server could do more
 *  at once, but not the browser demo, and whoever stops listening ends it. */
async function* fill(us: string, bestOf: BestOf, edits: Edits, board?: Board): AsyncGenerator<Board> {
  const ask = <T>(path: string, question: object) => load<T>(path, JSON.stringify(question)).promise
  const our = { us, best_of: bestOf, edits }
  yield (board ??= { ...(await ask<Board>('/api/league', our)), rows: {}, ours: null })
  for (const { id } of board.teams)
    if (!board.rows[id]) yield (board = { ...board, rows: { ...board.rows, [id]: await ask<Row>('/api/league/row', { ...our, them: id }) } })
  for (const { id } of board.teams) {
    await ask('/api/league/row', { ...our, us: id, them: us }) // the last question is about all of these
    yield board
  }
  if (board.teams.length) yield { ...board, ours: await ask<Board['ours']>('/api/league/ours', our) }
}

export function useLeague(): { board?: Board; error?: string } {
  const { series, edits } = useApp()
  const { us, bestOf } = series
  const key = JSON.stringify([us, bestOf, edits])
  const [state, setState] = useState<{ key: string; board?: Board; error?: string }>()
  useEffect(() => {
    let live = true
    const known = boards.get(key)
    const run = async () => {
      if (known?.ours) return
      if (boards.size > 20) boards.clear()
      for await (const board of fill(us, bestOf, edits, known)) {
        boards.set(key, board)
        if (!live) return
        setState({ key, board })
      }
    }
    run().catch((e: Error) => live && setState({ key, board: boards.get(key), error: e.message }))
    return () => {
      live = false
    }
  }, [us, bestOf, edits, key])
  return state?.key === key ? state : { board: boards.get(key) }
}

/** The easiest to run out of champions comes first, once every team is in. Until then nobody changes places. */
export function ranked({ teams, rows }: Board): Rival[] {
  const most = ({ id }: Rival) => rows[id].targets[0]?.lean ?? -1
  return teams.every(({ id }) => rows[id]) ? [...teams].sort((a, b) => most(b) - most(a)) : teams
}

/** Who runs out first. More than one if the simulation can't tell them apart. */
export function easiest(board: Board): Exposure[] {
  const all = ranked(board).flatMap(({ id }) => board.rows[id]?.targets.slice(0, 1) ?? [])
  return all.filter((t) => Math.round(all[0].lean * 100) - Math.round(t.lean * 100) <= 2).slice(0, 3)
}
