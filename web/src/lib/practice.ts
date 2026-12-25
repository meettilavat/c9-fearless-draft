/** What to practice. The server plays the same series with and without a champion and compares. */
import { useMemo } from 'react'
import { useQuery, type Role } from './api'
import { planRequest, playedGames, useApp } from './series'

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
}

/** Our own pools don't depend on what we plan to take, so changing the plan doesn't ask again. */
export function usePractice() {
  const { meta, series, edits } = useApp()
  const over = playedGames(series) >= series.bestOf
  const body = useMemo(() => ({ ...planRequest(meta, series, edits), wants: {} }), [meta, series, edits])
  return useQuery<PracticeData>(over ? null : '/api/practice', body)
}

export const points = (x: number) => Math.round(x * 100)
