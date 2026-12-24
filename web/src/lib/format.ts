import type { Macro, Role } from './api'

export const pct = (x: number) => `${Math.round(x * 100)}%`
export const roleName: Record<Role, string> = { top: 'Top', jungle: 'Jungle', mid: 'Mid', bot: 'Bot', support: 'Support' }

export const plural = (n: number, one: string, many = one + 's') => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

/** "games 3 to 5", "game 3" */
export const gameRange = (games: number[]) =>
  games.length === 1 ? `game ${games[0]}` : `games ${games[0]} ${games.length === 2 ? 'and' : 'to'} ${games[games.length - 1]}`

export const day = (iso: string, year = true) =>
  new Date(iso + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(year && { year: 'numeric' }) })

export function macroValue(kind: Macro['kind'], v: number | null) {
  if (v === null) return 'No data'
  if (kind === 'rate') return pct(v)
  if (kind === 'gold') return `${v < 0 ? '−' : '+'}${Math.abs(Math.round(v)).toLocaleString('en-US')}`
  if (kind === 'clock') return `${Math.floor(v / 60)}:${String(Math.round(v % 60)).padStart(2, '0')}`
  return v.toFixed(2)
}
