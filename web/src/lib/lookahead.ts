/** The draft room: what our next step does to the rest of the series, and what a finished draft did. See lookahead.py. */
import { useMemo } from 'react'
import { useQuery, type Advice, type Kind, type PoolRow, type Role } from './api.ts'
import { planRequest, useApp, type Aim, type BestOf, type Step } from './series.ts'

/** One of the target's champions, if we pick or ban it now. */
export interface Option {
  champion: string
  role: Role // who of ours would play it
  player: string | null
  stage_games: number // theirs on it
  can: boolean | null // whether they have ever played it, or null when their pool is unknown
  theirs: number // stage games of the target on it
  planned: boolean // this game's champion in the plan, or one the coach put there
  off: number // how often the target would then be off comfort late
  same: boolean // no clear difference to the first option
}
/** `base`: the same if we take none of these. It's missing when there was nothing to try. */
export interface Ahead { role: Role; game: number; late: number[]; runs: number; base?: number; options: Option[] }

export interface Seat { role: Role; player: string | null; champion: string | null; off: boolean | null } // off: null when we don't know what they can play
export interface Review {
  games: { us: Seat[]; them: Seat[] }[]
  late: number[]
  target: { role: Role; of: number; left: number; took: string[]; off: number | null; without: number | null; clear?: boolean } | null
  usual: { us: number | null; them: (number | null)[] } | null // off comfort late if we draft as usual, once every game is drafted
}

/** The games in which champions run out, as in planner.py. */
export const lateGames = (bestOf: BestOf) => ({ 1: [1], 3: [2, 3], 5: [3, 4, 5] })[bestOf]

/** What the target's champions would do if we take or ban them at this step of game `n`. */
export function useAhead(aim: Aim | null, n: number, at: number, ask: boolean) {
  const { meta, series, edits } = useApp()
  const { role, strength } = aim ?? {}
  const body = useMemo(() => {
    const game = series.games[n - 1]
    return { ...planRequest(meta, series, edits, n - 1), first: (game.usFirst ?? true) ? 'us' : 'them', role, strength, drafted: game.steps.slice(0, at) }
  }, [meta, series, edits, n, at, role, strength])
  const { data, loading, error } = useQuery<Ahead>(ask && aim ? '/api/lookahead' : null, body)
  return { ahead: ask && aim && !loading && !error ? data : undefined, loading: loading && !error }
}

/** What the draft of game `n` did, once it's finished. */
export function useReview(aim: Aim | null, n: number) {
  const { meta, series, edits } = useApp()
  const { role = null, strength = 'lean' } = aim ?? {}
  const body = useMemo(() => ({ ...planRequest(meta, series, edits, n), role, strength }), [meta, series, edits, n, role, strength])
  const { data, loading, error } = useQuery<Review>('/api/review', body)
  return { review: loading ? undefined : data, error }
}

const ROWS = 5, HELPS = 3 // a coach has thirty seconds for a step

/** How many rows to keep free for the target's champions, so nothing moves under the mouse when the answer comes in.
 *  `settled`: they have a champion already, or for a pick, we have one of theirs. */
export function room(action: Kind, n: number, bestOf: BestOf, target: PoolRow | undefined, settled: boolean): number {
  if (!target || settled || (action === 'ban' && n < lateGames(bestOf)[0])) return 0
  return Math.min(HELPS, target.champions.filter((c) => !c.gone).length)
}

/** What to list on our turn: the target's champions first, then what is good for this game anyway. */
export function choices(advice: Advice[], ahead: Ahead | undefined, target: PoolRow | undefined, rows: number) {
  const helps = ahead?.options.slice(0, HELPS) ?? []
  const wait = ahead ? 0 : rows
  const pool = new Set(wait || helps.length ? target?.champions.map((c) => c.champion) : []) // those have their place above
  return { helps, today: advice.filter((a) => !pool.has(a.champion)).slice(0, ROWS - Math.max(wait, helps.length)) }
}

/** How many steps stay when a rehearsal goes back to our last decision, or null if we haven't made one yet. */
export function lastChoice(steps: Step[], drafted: number): number | null {
  const at = steps.slice(0, drafted).findLastIndex((s) => s.who === 'us')
  return at < 0 ? null : at
}
