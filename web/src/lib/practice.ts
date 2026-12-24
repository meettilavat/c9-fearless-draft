/** What to practice, and what one pick is worth. The server plays the same series with and without it and compares. */
import { useMemo } from 'react'
import { useQuery, type Role } from './api'
import { planRequest, playedGames, useApp, type Aim } from './series'

export interface Learnable {
  champion: string
  stage_games: number
  use: number // share of recent games it was picked or banned in
  free: number // how often nobody has picked it when the late games start
  there: number // share of late games in which it is neither picked before nor banned
  off: number // how often the player is off comfort late once it is ready
  drop: number
}
interface Who { role: Role; player_id: string | null; player: string | null; role_swap: boolean; comfort: number }
/** One of our players: how often they are off comfort late if they are the target (`now`), or if nobody is after them. */
export interface Exposed extends Who {
  known: true
  now: number
  normal: number
  tried: number
  learn: Learnable[]
  then: { champion: string; off: number } | null // a second champion on top of the first one listed
}
export type Learner = Exposed | (Who & { known: false })
export interface PracticeData {
  late: number[]
  best_of: number
  runs: number
  players: Learner[] // whoever they can hurt most comes first
  /** The most exposed player a new champion would help. `normal` is with it, if nobody goes after them. */
  answer: { role: Role; normal: number; popular: Learnable | null } | null // popular: everybody wants it, but it would help less
  on_stage: { change: number; z: number; players: number }
}

export interface PickWorth {
  champion: string
  gain: number // how much more often the target is off comfort late than if we take none of their champions next game
  clear: boolean // more than noise
  get: number // how often we get it once it is in the plan
  player: string | null // who of ours would play it
  stage_games: number
  can: boolean | null // whether they can, or null when their pool is unknown
}
export interface WorthData { them: string; role: Role; strength: string; game: number; late: number[]; runs: number; base: number; picks: PickWorth[] }

/** Our own pools don't depend on what we plan to take, so changing the plan doesn't ask again. */
export function usePractice() {
  const { meta, series, edits } = useApp()
  const over = playedGames(series) >= series.bestOf
  const body = useMemo(() => ({ ...planRequest(meta, series, edits), wants: {} }), [meta, series, edits])
  return useQuery<PracticeData>(over ? null : '/api/practice', body)
}

/** Which of the target's champions to take first in the next game. While that is worked out again, the last answer stays. */
export function useWorth(aim: Aim | null): { worth: WorthData | null; loading: boolean } {
  const { meta, series, edits } = useApp()
  const { role, strength } = aim ?? {}
  const body = useMemo(() => ({ ...planRequest(meta, series, edits), role, strength }), [meta, series, edits, role, strength])
  const { data, loading, error } = useQuery<WorthData>(aim ? '/api/worth' : null, body)
  const same = data && data.them === series.them && data.role === role && data.game === playedGames(series) + 1
  return { worth: same && !error ? data : null, loading }
}

export const points = (x: number) => Math.round(x * 100)
