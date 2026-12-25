import { useEffect, useState } from 'react'

export const ROLES = ['top', 'jungle', 'mid', 'bot', 'support'] as const
export type Role = (typeof ROLES)[number]
export type Side = 'blue' | 'red'
export type Kind = 'pick' | 'ban'
export type Who = 'us' | 'them'
export type Strength = 'lean' | 'commit'
export type Level = 'main' | 'ready' | 'off'
export type ByRole<T> = Partial<Record<Role, T>>

export interface Edits {
  lineups: Record<string, ByRole<string>>
  pools: Record<string, Record<string, Level>>
  disabled?: string[] // champions Riot has taken out of pro play for now, in order. Missing when there are none
}

export interface RosterInfo { season: string; status: string; source: string; checked: string; returning: number }
export interface Team {
  id: string
  name: string
  league: string
  games: number
  last_played: string | null
  roster: RosterInfo | null
  lineup: ByRole<{ id: string; name: string }>
}
export interface Champion { name: string; roles: Record<Role, number>; presence: number; games: number; wins: number }
export interface Person { id: string; name: string; role: Role; games: number; team: string }
export interface Meta {
  teams: Team[]
  us: string
  them: string
  champions: Champion[]
  players: Person[]
  draft_order: { action: Kind; who: 'first' | 'second' }[]
  comfort_games: number
  season: { games: number; blue_wins: number; first_wins: number }
  data: { games: number; series: number; patch: string; demo: boolean; source: 'grid' | 'public' | 'demo'; from: string; to: string }
}

export interface PoolChampion { champion: string; games: number; wins: number; gone: boolean }
export interface Player {
  role: Role
  player_id: string | null
  player: string | null
  champions: PoolChampion[]
  known: boolean
  role_swap: boolean
  edited: boolean
}

type Share = [champion: string, share: number]
export interface Board {
  off: number[][][] // [us, them][game][role]
  left: number[][][]
  likely: Share[][][][]
  gone_by: Record<string, number[]>[][] // [us, them][role]{champion: by game}
  late_them: number[]
  late_us: number | null
  all_us: number | null
  took: number[][] // [game][role] how many comfort champions of that opponent we pick
  take: Share[][] // by game: what we take from the target, and how often it is still there before that game
  next: string[] // and what we take once all of those are gone
  ban: Share[][] // by game: three bans, those at the target first, and how often we make them
}
/** One of the target's comfort champions that one of our own players could play. */
export interface Theirs {
  champion: string
  late: number // how often the target ends up on it late in the series if we draft normally
  player: string | null // who of ours would play it
  stage_games: number
  can: boolean | null // null: we don't know what our player can play
  comfort: boolean // is it a comfort champion of our player too?
}
export interface Target {
  role: Role
  order: Theirs[] // the best to take first
  normal: number
  lean: number
  commit: number
  cost: Record<Strength, Price | null> // null: none of ours is off comfort noticeably more often
}
/** Who of ours pays most for a plan: how much more often they're off comfort, and the games where it's worst. */
export interface Price { role: Role; more: number; most_in: number[] }
export type Gain = [champion: string, whenFirst: number, whenSecond: number]
export interface PlanData {
  games: number[]
  late: number[]
  runs: number
  best_of: number
  bans: Record<Strength, number> // how many of our bans go at the target in each late game
  teams: { id: string; name: string; players: Player[] }[]
  targets: Target[]
  boards: Record<string, Board>
  first_pick: { gain_first: Gain[]; gain_second: Gain[] } | null
  played: Record<Who, ByRole<string>>[]
}

export interface Advice {
  champion: string
  role: Role
  player: string | null
  player_games: number
  added: boolean // not seen on stage: a coach says they can play it
  player_wins: number
  team_rate: number
  presence: number
  ours?: number
  theirs?: number
  probability?: number
}
export interface PoolRow { role: Role; player_id: string | null; player: string | null; champions: PoolChampion[] }
export interface DraftAdvice {
  turn: { seq: number; action: Kind; side: Side; ours: boolean } | null
  suggested: Advice[]
  predicted: Advice[]
  pools: Record<Who, PoolRow[]>
  roles: Record<Side, Record<string, Role>>
}

export interface Rate { champion: string; games: number; rate: number }
export interface Macro {
  key: string
  label: string
  kind: 'rate' | 'gold' | 'clock' | 'number'
  value: number | null
  league: number | null
  n: number
  z: number
}
export interface GameNumberRow { game: number; picks: number; comfort: number; new: number }
export interface ScoutPlayer extends Player {
  depth: number
  usual: [Role, number] | null
  last_team: string | null
  stage_games: number
  here: number
  here_wins: number
}
export interface Report {
  team: { id: string; name: string; league: string }
  roster: RosterInfo | null
  players: ScoutPlayer[]
  games: number
  standouts: { kind: string; z: number; text: string; detail: string }[]
  window?: { from: string; to: string; same_players: number }
  record?: { wins: number; losses: number }
  macro: Macro[]
  draft: null | {
    games: number
    picks: (Rate & { wins: number; roles: Role[] })[]
    bans: Rate[]
    early_bans: Rate[]
    banned_against: Rate[]
    opening: Record<'first' | 'second', { games: number; champions: Rate[] }>
    last_pick_roles: Record<Role, number>
    flex: { champion: string; roles: ByRole<number> }[]
  }
  setups: { side: Side; order: 'first' | 'second'; games: number; wins: number; league_games: number; league_wins: number }[]
  by_game: { team: GameNumberRow[]; league: GameNumberRow[] } | null
  series: { series_id: string; date: string; event: string; stage: string; opponent: string; won: number; lost: number }[]
}

export interface SeriesRow {
  series_id: string
  date: string
  event: string
  stage: string
  games: number
  teams: string[]
  score: number[]
}
export interface ReplayStep {
  action: Kind
  side: Side
  champion: string
  rank: number | null
  top: { champion: string; probability: number }[]
}
export interface ReplayGame {
  number: number
  patch: string
  blue: string
  red: string
  first_side: Side
  winner: Side
  minutes: number
  locked: string[]
  steps: ReplayStep[]
  played: { side: Side; role: Role; player: string; champion: string; games_before: number; off: boolean; said: number | null }[]
  gold: { minute: number; blue_lead: number }[]
}
export interface Replay {
  series_id: string
  event: string
  stage: string
  date: string
  teams: string[]
  score: number[]
  games: ReplayGame[]
  actions: number
  top1: number
  top5: number
}

export interface HitRates { n: number; top1: number; top3: number; top5: number; top10: number }
export interface Bin { from: number; to: number; said: number; happened: number; n: number }
export type Accuracy = Record<Kind, { model: HitRates; popular: HitRates }>
export interface ProofData {
  start: string
  end: string
  games: number
  red_first_games: number
  actions: Accuracy
  by_league: Record<string, Accuracy>
  by_first: Record<Side, Accuracy>
  by_month: Record<string, Accuracy>
  percentages: { raw: Bin[]; corrected: Bin[]; factor: Record<Kind, number> }
  series: {
    series: number
    player_games: number
    by_game: { game: number; n: number; said: number; happened: number }[]
    reliability: Bin[]
    brier: number
    brier_average: number
    low_third: number
    high_third: number
    left_mean_error: number
  }
  drain: { player_games: number; players: number; bins: { from: number; to: number; n: number; raw: number; adjusted: number }[]; slope: number; z: number }
  winners: { games: number; strength: { accuracy: number }; strength_and_draft: { accuracy: number } }
}

async function request<T>(path: string, body?: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body } : undefined)
  } catch {
    throw new Error('The Fearless server isn’t answering. Start it with “uv run fearless serve”, then reload this page.')
  }
  if (!res.ok) {
    const detail = await res.json().then((j) => j.detail, () => null)
    throw new Error(typeof detail === 'string' ? detail : `The server returned an error (${res.status}).`)
  }
  return res.json()
}

interface Entry<T> { promise: Promise<T>; data?: T }
const cache = new Map<string, Entry<unknown>>()

function load<T>(path: string, body?: string): Entry<T> {
  const key = path + (body ?? '')
  const known = cache.get(key) as Entry<T> | undefined
  if (known) return known
  if (cache.size > 100) cache.clear()
  const entry: Entry<T> = { promise: request<T>(path, body) }
  cache.set(key, entry)
  entry.promise.then((data) => (entry.data = data), () => cache.delete(key)) // a failed request is tried again next time
  return entry
}

/** Load JSON. While something new loads, the previous data stays, so the page dims instead of jumping. */
export function useQuery<T>(path: string | null, body?: unknown) {
  const json = body === undefined ? undefined : JSON.stringify(body)
  const key = path && path + (json ?? '')
  const [state, setState] = useState<{ key: string | null; data?: T; error?: string }>(() => {
    const data = key ? (cache.get(key)?.data as T | undefined) : undefined
    return { key: data === undefined ? null : key, data }
  })
  useEffect(() => {
    if (!path) return
    let live = true
    load<T>(path, json).promise.then(
      (data) => live && setState({ key, data }),
      (e: Error) => live && setState((s) => ({ key, data: s.data, error: e.message })),
    )
    return () => {
      live = false
    }
  }, [path, key, json])
  const settled = state.key === key
  return { data: state.data, error: settled ? state.error : undefined, loading: !!key && !settled }
}
