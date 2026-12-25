/** The other side of a plan: what it costs us, and what is left of it if the other team sees it coming. */
import { useMemo } from 'react'
import { useQuery, type PlanData, type Role, type Strength } from './api.ts'
import { gameRange, pct, plural } from './format.ts'
import { planRequest, useApp, type Aim } from './series.ts'

export interface CounterData {
  them: string
  role: Role // whom we go after
  strength: Strength
  from: number // the first game in which their team opens with one of that player's champions
  runs: number
  answered: number // how often that player is off comfort late then
  next: { role: Role; from: number; normal: number; off: number } | null // whom to go after once we've seen it
}

/** Whether this answer is about this plan. While a new one is on its way, the one before is still there. */
export const isAbout = (answer: CounterData | undefined, plan: PlanData, { role, strength }: Aim) =>
  answer?.them === plan.teams[1].id && answer.role === role && answer.strength === strength

/** What is left of this plan if they answer it. Waits for the plan itself, so the two don't slow each other down. */
export function useCounter(plan: PlanData, aim: Aim) {
  const { meta, series, edits } = useApp()
  const body = useMemo(() => planRequest(meta, series, edits), [meta, series, edits])
  const waiting = useQuery('/api/plan', body).loading // the page has asked for it already
  const query = useQuery<CounterData>(waiting ? null : '/api/counter', { ...body, ...aim })
  return { ...query, data: !query.error && isAbout(query.data, plan, aim) ? query.data : undefined }
}

const nameOf = (team: PlanData['teams'][number], role: Role) => team.players.find((p) => p.role === role)?.player

/** Who of ours pays for the plan, if anybody does. */
export function price(plan: PlanData, { role, strength }: Aim): string {
  const cost = plan.targets.find((t) => t.role === role)!.cost[strength]
  if (!cost) return ''
  const most = cost.most_in.length ? `, most of all in ${gameRange(cost.most_in)}` : ''
  return `The price: ${nameOf(plan.teams[0], cost.role)} is off comfort ${plural(Math.round(cost.more * 100), 'point')} more often${most}.`
}

/** The other team's best answer to the plan, and whom to go after then. */
export function ifTheySeeIt(plan: PlanData, { role, strength, from, answered, next }: CounterData): string {
  const target = plan.targets.find((t) => t.role === role)!, planned = target[strength], [, them] = plan.teams
  const seen = `the other team sees it coming and uses its first pick on one of ${nameOf(them, role)}’s champions${plan.late.length > 1 ? ` from game ${from} on` : ''}`
  if (2 * answered >= target.normal + planned) return `Even if ${seen}, it’s still ${pct(answered)}.` // at least half of what the plan gains
  const less = Math.round(answered * 100) < Math.round(target.normal * 100) ? `, less than the ${pct(target.normal)} without a plan` : ''
  const drops = `If ${seen}, the ${pct(planned)} drops to ${pct(answered)}${less}.`
  if (!next) return drops
  const then = gameRange(plan.late.filter((g) => g >= next.from))
  return `${drops} Then go after ${nameOf(them, next.role)}: off comfort ${pct(next.off)} of the time in ${then}, instead of ${pct(next.normal)}.`
}
