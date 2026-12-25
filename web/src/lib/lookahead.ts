/** The draft room: what the plan wants from our next step, what that step does to the rest of the series, and what a finished
 *  draft did. The names come from the plan as the Plan page shows it, the numbers next to them from lookahead.py. */
import { useMemo, useState } from 'react'
import { useQuery, type Advice, type Kind, type PlanData, type Role } from './api.ts'
import { planRequest, useApp, type Aim, type Series, type Step } from './series.ts'

/** What one of the target's champions does if we pick or ban it now. */
export interface Effect {
  champion: string
  off: number // how often the target would then be off comfort late
  clear: boolean // more often than with none of theirs, and more than the noise
  same: boolean // no clear difference to the first one
}
/** `base`: the same if we take none of theirs in this game. It's missing when there was nothing to find out. */
export interface Ahead { role: Role; game: number; late: number[]; runs: number; base?: number; options: Effect[] }

export interface Seat { role: Role; player: string | null; champion: string | null; off: boolean | null } // off: null when we don't know what they can play
export interface Review {
  games: { us: Seat[]; them: Seat[] }[]
  late: number[]
  target: { role: Role; of: number; left: number; took: string[]; off: number | null; without: number | null; clear?: boolean } | null
  usual: { us: number | null; them: (number | null)[] } | null // off comfort late if we draft as usual, once every game is drafted
}

type PlanRequest = ReturnType<typeof planRequest>

/** The plan for game `n` the way the Plan page had it before this draft. The first step of a draft settles who picks first,
 *  and that shouldn't turn the plan over in the coach's hands. */
export function useGamePlan(n: number, ask: boolean) {
  const { meta, series, edits } = useApp()
  const { steps, usFirst } = series.games[n - 1]
  const [known, setKnown] = useState<Record<number, boolean | null>>({}) // by game: who picks first, as far as the plan knew
  if (!(n in known) || (!steps.length && known[n] !== usFirst)) setKnown({ ...known, [n]: usFirst })
  const first = n in known ? known[n] : usFirst
  const request: PlanRequest = useMemo(() => {
    const games = series.games.map((g, i) => (i === n - 1 ? { ...g, usFirst: first, steps: [] } : g))
    return planRequest(meta, { ...series, games }, edits, n - 1)
  }, [meta, series, edits, n, first])
  const { data, loading, error } = useQuery<PlanData>(ask ? '/api/plan' : null, request)
  const right = data && data.games[0] === n && data.teams[0].id === series.us && data.teams[1].id === series.them
  return { request, plan: right ? data : undefined, waiting: loading && !error }
}

/** What each of the target's `champions` does if it's our pick or ban now, in a draft with these steps so far. `rank`: the
 *  best first. */
export function useAhead(request: PlanRequest, aim: Aim | null, usFirst: boolean, drafted: string[], champions: string[], rank: boolean) {
  const body = aim && { ...request, role: aim.role, strength: aim.strength, begins: usFirst ? 'us' : 'them', drafted, champions, rank }
  const { data, loading, error } = useQuery<Ahead>(aim && champions.length ? '/api/lookahead' : null, body)
  return { ahead: champions.length && !loading && !error ? data : undefined, looking: loading && !error }
}

/** What the draft of game `n` did, once it's finished. */
export function useReview(aim: Aim | null, n: number) {
  const { meta, series, edits } = useApp()
  const { role = null, strength = 'lean' } = aim ?? {}
  const body = useMemo(() => ({ ...planRequest(meta, series, edits, n), role, strength }), [meta, series, edits, n, role, strength])
  const { data, loading, error } = useQuery<Review>('/api/review', body)
  return { review: loading ? undefined : data, error }
}

// ---- what to list on our turn ----

/** What the plan says about our next step. */
export interface Wish {
  own: string[] // the coach's own choices for this turn
  theirs: string[] // the target's champions to take or ban now: what the plan has for this game, then what we do if that's gone
  other: string[] // the plan's other bans
  planned: string[] // what the Plan page names for this turn
  take: string[] // the target's champion that the plan has for this game, gone or not
  keep: string[] // what we save, for a later game or, when we ban, for our own pick in this one
  done: string[] // the target's champions we have picked in this game already, or banned when it's our ban
}

/** `ours` is what we have picked and banned in this game so far, `gone` everything that nobody can take any more. */
export function wishOf(plan: PlanData | undefined, aim: Aim | null, n: number, action: Kind, wants: Series['wants'], ours: Record<Kind, string[]>, gone: Set<string>): Wish {
  const free = (champions: string[]) => [...new Set(champions)].filter((c) => !gone.has(c))
  const target = plan?.targets.find((t) => t.role === aim?.role), board = plan?.boards[target ? `${target.role}:${aim!.strength}` : 'none']
  const pool = new Set(plan?.teams[1].players.find((p) => p.role === target?.role)?.champions.map((c) => c.champion))
  const [take, bans] = [board?.take[0] ?? [], board?.ban[0] ?? []].map((shares) => shares.map(([c]) => c))
  const names = target?.order.filter((c) => c.comfort || c.can === null || take.includes(c.champion)).map((c) => c.champion) ?? []
  const mine = wants[n] ?? { pick: [], ban: [] }, own = free(mine[action])
  const picked = ours.pick.filter((c) => pool.has(c))
  if (action === 'pick') {
    const later = Object.entries(wants).flatMap(([game, w]) => (+game > n ? w.pick : []))
    const at = Math.max(0, ...take.map((c) => names.indexOf(c) + 1))
    const list = [...take, ...names.slice(at), ...names.slice(0, at)].filter((c) => !later.includes(c) && !mine.ban.includes(c)) // like one_per_game in planner.py
    const theirs = free([...own.filter((c) => pool.has(c)), ...(picked.length ? [] : list)])
    return { own, theirs, other: [], planned: free([...own, ...(picked.length ? [] : take)]), take, keep: later, done: picked }
  }
  const keep = [...mine.pick, ...(picked.length ? [] : take)], late = !!target && n >= plan!.late[0]
  const done = ours.ban.filter((c) => pool.has(c)), most = late ? plan!.bans[aim!.strength] : 0
  const more = Math.max(0, most - done.filter((c) => !mine.ban.includes(c)).length)
  const aimed = [...bans, ...names].filter((c) => pool.has(c) && !mine.ban.includes(c) && !keep.includes(c)) // and if those are gone, the next on the list
  const theirs = more ? free([...own.filter((c) => pool.has(c)), ...free(aimed).slice(0, more), ...bans.filter((c) => pool.has(c))]) : []
  return { own, theirs, other: free(bans.filter((c) => !theirs.includes(c))), planned: free([...own, ...bans]), take, keep, done }
}

const ROWS = 5, THEIRS = 3 // a coach has thirty seconds for a step

/** The rows on our turn: the coach's own choices, the target's champions, then what is good for this game. `advice` starts with
 *  what the plan wants and leaves out what suits no role that is still open. `pool` is every champion of the target. A player
 *  of ours who has a champion in the coach's plan for this game doesn't get one of the target's too, as in `one_per_game`. */
export function rowsOf(action: Kind, advice: Advice[], wish: Wish, pool: string[]) {
  const mine = advice.filter((a) => wish.own.includes(a.champion))
  const busy = action === 'pick' ? mine.filter((a) => !pool.includes(a.champion)).map((a) => a.role) : []
  const theirs = advice.filter((a) => wish.theirs.includes(a.champion) && (mine.includes(a) || !busy.includes(a.role))).slice(0, THEIRS)
  const own = mine.filter((a) => !theirs.includes(a))
  const hidden = new Set([...wish.keep.filter((c) => !wish.own.includes(c)), ...(theirs.length ? pool : [])]) // the target's have their place above
  const today = advice.filter((a) => !own.includes(a) && !hidden.has(a.champion)).slice(0, Math.max(0, ROWS - theirs.length - own.length))
  return { own, theirs, today }
}

/** The plan's order is from before the draft. Once its champion for this turn is gone, what the others do now decides. */
export const needsRanking = (theirs: Advice[], wish: Wish) => theirs.length > 1 && !theirs.some((a) => wish.planned.includes(a.champion))

/** The target's champions in the order the look-ahead gives them, as soon as it has. */
export function ranked(theirs: Advice[], ahead?: Pick<Ahead, 'options'>) {
  const at = new Map(ahead?.options.map((o, i) => [o.champion, i]))
  return at.size ? [...theirs].sort((a, b) => (at.get(a.champion) ?? ROWS) - (at.get(b.champion) ?? ROWS)) : theirs
}

/** How many steps stay when a rehearsal goes back to our last decision, or null if we haven't made one yet. */
export function lastChoice(steps: Step[], drafted: number): number | null {
  const at = steps.slice(0, drafted).findLastIndex((s) => s.who === 'us')
  return at < 0 ? null : at
}
