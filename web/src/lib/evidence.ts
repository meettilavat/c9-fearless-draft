import type { ProofData, Role } from './api'

/** Off comfort by how many of a player's champions the other team had taken. The last level counts "or more". These are rates
 *  for the average player, with who it is, how many champions they know and the game number held equal. */
export interface Level { taken: number; n: number; happened: number; said: number }
/** The same as plain counts, for players who know about equally many champions. */
export interface Counted { from: number; to: number | null; levels: { taken: number; n: number; off: number }[] }
/** Points more often off comfort for every ten points of a player's usual champions that are gone, and its error. */
export interface Effect { points: number; error: number; z: number; n: number }

interface Late { off: number; of: number; said: number | null }
/** The player the plan named against the other four, and how many of that player's champions were taken in a series. */
export interface Summary { named: Late; others: Late; took: number; took_normal: number; took_lean: number }
/** How far off it was, and the error of that: for the player it named, and over all five. */
export interface Calls extends Summary { plans: number; series: number; gap: number; error: number; gap_all: number; error_all: number }

/** How often the target is off comfort late in simulated series, with parts of the plan left out or changed. See parts.py. */
export type PlanParts = { matchups: number; targets: number; runs: number }
  & Record<'usual' | 'bans' | 'picks' | 'lean' | 'random' | 'reversed' | 'commit', { target: number; points: number; error: number }>

/** What the other team's picks do to a player, measured on one record of real series. */
export interface Measured {
  start: string
  end: string
  series: number
  players: number
  pool: number // how many champions a player was comfortable on, on average
  taken: { levels: Level[]; happened: Effect }
  counted: Counted[]
  regions: Record<string, { series: number; players: number; happened: Effect; levels: Level[] }>
  placebo: Record<'theirs_or_not' | 'not_theirs' | 'taken_in_another_series', Effect>
  focus: { teams: number; happened: number; normal: number }
  calls: Calls
  plan: Record<'3' | '5', PlanParts>
}
/** The licensed data first, which also has gold and positions. `public` is the check on matches it doesn't have. */
export interface Evidence extends Measured {
  gold_in_lane: Record<'minute_10' | 'minute_15', { gold: number; error: number; typical_gap: number; lanes: number }>
  public: Measured & { worlds: Calls }
}
/** How often the app was right on both. */
export type Results = ProofData & { public: ProofData }

export interface PastGame { champion: string | null; off: boolean | null; said: number | null; took: string[] } // off is null for a stand-in
export interface PastPlayer {
  role: Role
  player: string | null
  pool: number
  normal: number | null
  lean: number | null
  games: PastGame[]
  took_normal?: number // only for the player the plan named
  took_lean?: number
}
export interface Meeting {
  series_id: string
  date: string
  event: string
  stage: string // "Week 3" or "Round 1" only says something next to the event
  best_of: number
  score: [us: number, them: number]
  late: number[]
  call: Role | null
  players: PastPlayer[]
}
export interface PastMeetings {
  us: string
  them: string
  seasons: number[]
  season: number | null
  meetings: Meeting[]
  summary: Summary | null
}
