import type { Role } from './api'

/** What the other team's picks do to a player, measured on real series. */
export interface Evidence {
  start: string
  end: string
  series: number
  players: number
  taken: { levels: { taken: number; n: number; happened: number; said: number }[] } // the last one counts "or more"
  focus: { teams: number; happened: number; normal: number }
  calls: Summary & { plans: number }
  gold_in_lane: Record<'minute_10' | 'minute_15', { gold: number; error: number; typical_gap: number; lanes: number }>
  map_habits: Record<string, { spread_players: number; spread_games: number }>
}

interface Late { off: number; of: number; said: number | null }
/** The player the plan named against the other four, and how many of that player's champions were taken in a series. */
export interface Summary { named: Late; others: Late; took: number; took_normal: number; took_lean: number }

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
  stage: string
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
