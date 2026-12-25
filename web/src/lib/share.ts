/**
 * A plan on its way to someone else: as a link, as a file, or as text for a chat. The link carries the whole plan after the "#", the
 * part of an address that browsers never send to a server. Whatever comes in is rebuilt field by field, and never used as it came.
 */
import type { Edits, Kind, Level, Meta, PlanData, Role, Side, Strength } from './api'
import { gameRange, pct } from './format.ts'
import { aimOf, lineupOf, type Aim, type BestOf, type Game, type Plan, type Series } from './series.ts'

const MOST = { code: 16_000, text: 200_000, planned: 20, name: 40, disabled: 40 } // no real plan comes near these
const ROLES: Role[] = ['top', 'jungle', 'mid', 'bot', 'support']
const CHAMPION = /^\p{Lu}[\p{L}\p{N} .'’&-]{0,29}$/u // not only those in the match data: a draft can have a newer one

/** "Vi, Zac and Sejuani" */
export const and = (items: string[]) => new Intl.ListFormat('en-GB').format(items)
/** "Vi, Zac or Sejuani" */
export const either = (items: string[]) => new Intl.ListFormat('en-GB', { type: 'disjunction' }).format(items)
export const nobodyCan = (disabled: string[]) => `Disabled: neither team can pick or ban ${either(disabled)}.`

// ---- out ----------------------------------------------------------------------------------------------

/** What a link or a file holds. Changes to other teams and their players stay with the coach who made them. */
export function toSend({ series, edits }: Plan, meta: Meta) {
  const teams = meta.teams.filter((t) => t.id === series.us || t.id === series.them)
  const players = teams.flatMap((t) => Object.values(lineupOf(meta, edits, t)).map((p) => p.id))
  const only = <T extends object>(all: Record<string, T>, ids: string[]) => Object.fromEntries(Object.entries(all).filter(([id, x]) => ids.includes(id) && Object.keys(x).length))
  const { lineups, pools, disabled } = edits
  return { version: 2, series, edits: { lineups: only(lineups, [series.us, series.them]), pools: only(pools, players), ...(disabled?.length && { disabled }) } }
}

export const samePlan = (a: Plan, b: Plan, meta: Meta) => JSON.stringify(toSend(a, meta)) === JSON.stringify(toSend(b, meta))

/** The plan as letters and digits that fit in an address. */
export async function pack(plan: object): Promise<string> {
  const bytes = await drain(new Blob([JSON.stringify(plan)]).stream().pipeThrough(new CompressionStream('deflate')))
  return '1' + btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join('')).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

/** The plan in a few lines: whom to go after, and what to take and ban in each game. `leftOut` says which of the coach's champions the plan can't use. */
export function planText(plan: PlanData, series: Series, disabled: string[] = [], leftOut: (champion: string) => unknown = (c) => disabled.includes(c)): string {
  const [us, them] = plan.teams, aim = aimOf(series, plan), target = plan.targets.find((t) => t.role === aim?.role)
  const board = plan.boards[aim ? `${aim.role}:${aim.strength}` : 'none']
  const name = them.players.find((p) => p.role === aim?.role)?.player
  /** What the sheet shows for a game: the coach's own first, then what the plan adds. */
  const list = (game: number, kind: Kind) => {
    const mine = (series.wants[game]?.[kind] ?? []).filter((c) => !leftOut(c)), ideas = (kind === 'pick' ? board.take : board.ban)[game - plan.games[0]]
    return and([...mine, ...ideas.map(([c]) => c).filter((c) => !mine.includes(c))])
  }
  return [
    `${us.name} against ${them.name}, best of ${plan.best_of}`,
    target && aim
      ? `Go after ${name} (${aim.role}): off their comfort champions ${pct(target[aim.strength])} of the time in ${gameRange(plan.late)} of ${plan.runs} simulated series, instead of ${pct(target.normal)}.`
      : 'Draft normally, nobody in particular to go after.',
    ...plan.games.map((g) => [`Game ${g}:`, list(g, 'pick') && `take ${list(g, 'pick')},`, `ban ${list(g, 'ban')}.`].filter(Boolean).join(' ')),
    ifGone(plan, aim),
    disabled.length > 0 && nobodyCan(disabled),
  ].filter(Boolean).join('\n')
}

/** What to do when a champion we want is gone: the next on the sheet, and then what follows in the target’s list. */
export function ifGone(plan: PlanData, aim: Aim | null): string {
  if (!aim) return ''
  const { take, next } = plan.boards[`${aim.role}:${aim.strength}`], picks = take.flat().map(([c]) => c)
  if (picks.length < 2) return picks.length && next.length ? `If ${picks[0]} is gone, take ${either(next)}.` : ''
  return `If a pick is gone, take the next${next.length ? `, and once those are gone, ${either(next)}` : ''}.`
}

// ---- in -----------------------------------------------------------------------------------------------

class OtherData extends Error {}

async function drain(stream: ReadableStream<Uint8Array>, most = Infinity) {
  const reader = stream.getReader(), parts: Uint8Array[] = []
  for (let size = 0; ; ) {
    const { done, value } = await reader.read()
    if (done) break
    size += value.length
    if (size > most) {
      void reader.cancel().catch(() => {})
      throw new Error('too long')
    }
    parts.push(value)
  }
  return new Uint8Array(await new Blob(parts as BlobPart[]).arrayBuffer())
}

export async function unpack(code: string): Promise<unknown> {
  const letters = /^1([\w-]+)/.exec(code)?.[1] // a chat can glue a bracket or a full stop to the end
  if (!letters || code.length > MOST.code) throw new Error('not a plan')
  const bytes = Uint8Array.from(atob(letters.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0))
  const text = await drain(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate')), MOST.text)
  return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(text))
}

/** Rebuilds a plan from what this copy of Fearless knows, or throws. */
export function readPlan(x: unknown, meta: Meta): Plan {
  const bad = (): never => {
    throw new Error('not a plan')
  }
  const text = (v: unknown) => (typeof v === 'string' ? v : bad())
  const list = (v: unknown, most: number): unknown[] => (Array.isArray(v) && v.length <= most ? v : bad())
  const object = (v: unknown) => (typeof v === 'object' && v && !Array.isArray(v) ? (v as Record<string, unknown>) : bad())
  const map = <T>(v: unknown, to: (key: string, value: unknown) => [string, T]) => Object.fromEntries(Object.entries(object(v)).map(([key, value]) => to(key, value))) as Record<string, T>
  const oneOf = <T>(v: unknown, options: readonly T[]): T => (options.includes(v as T) ? (v as T) : bad())
  const known = (names: Set<string>) => (v: unknown): string => {
    if (names.has(text(v))) return v as string
    throw new OtherData()
  }
  const team = known(new Set(meta.teams.map((t) => t.id)))
  const champion = (v: unknown) => (CHAMPION.test(text(v)) ? (v as string) : bad())
  const inData = known(new Set([...meta.players, ...meta.teams.flatMap((t) => Object.values(t.lineup))].map((p) => p.id)))
  const player = (v: unknown) => {
    if (!text(v).startsWith('new:')) return inData(v)
    const name = [...(v as string).slice(4).replace(/\p{C}/gu, '').trim()].slice(0, MOST.name).join('') // \p{C}: control characters and the like
    return name ? `new:${name}` : bad()
  }
  const distinct = (names: string[]) => (new Set(names).size === names.length ? names : bad())

  const plan = object(x), s = object(plan.series), e = object(plan.edits)
  oneOf(plan.version, [2])
  const [us, them] = distinct([team(s.us), team(s.them)])
  const games = list(s.games, 5).map((g): Required<Game> => {
    const { usSide, usFirst, steps } = object(g)
    const names = list(steps, meta.draft_order.length).map((c, i) => (c === '' && meta.draft_order[i].action === 'ban' ? '' : champion(c)))
    distinct(names.filter(Boolean))
    return { usSide: oneOf<Side>(usSide, ['blue', 'red']), usFirst: oneOf(usFirst, [true, false, null]), steps: names }
  })
  if (games.length < 5) bad()
  const aim = (v: unknown): Aim => ({ role: oneOf(object(v).role, ROLES), strength: oneOf<Strength>(object(v).strength, ['lean', 'commit']) })
  const planned = (v: unknown) => distinct(list(v, MOST.planned).map(champion))
  const luck = (v: unknown) => (Number.isInteger(v) && (v as number) >= 0 && (v as number) < 2 ** 32 ? (v as number) : bad())
  const series: Required<Omit<Series, 'rehearsal'>> & Pick<Series, 'rehearsal'> = { // Required: a field that isn't read here would get lost on the way
    us, them, bestOf: oneOf<BestOf>(s.bestOf, [1, 3, 5]), games, target: s.target === null || s.target === 'best' ? s.target : aim(s.target),
    wants: map(s.wants, (game, w) => [oneOf(game, ['1', '2', '3', '4', '5']), { pick: planned(object(w).pick), ban: planned(object(w).ban) }]),
    ...(s.rehearsal !== undefined && { rehearsal: luck(s.rehearsal) }), // plans from before there were rehearsals don't have one
  }
  const lineups = map(e.lineups, (t, roles) => [team(t), map(roles, (role, p) => [oneOf<string>(role, ROLES), player(p)])])
  const pools = map(e.pools, (p, levels) => [player(p), map(levels, (c, level) => [champion(c), oneOf<Level>(level, ['main', 'ready', 'off'])])])
  const disabled = distinct(list(e.disabled ?? [], MOST.disabled).map(champion)).sort() // plans from before there was a list have none
  return { series, edits: toSend({ series, edits: { lineups, pools, disabled } as Edits }, meta).edits }
}

const opened = async (source: Promise<unknown>, meta: Meta, otherwise: string) => {
  try {
    return readPlan(await source, meta)
  } catch (e) {
    throw new Error(e instanceof OtherData ? 'This plan was made with other match data. It has teams or players that aren’t in yours.' : otherwise)
  }
}

/** The plan in a link or a file. Fails with a sentence for the reader. */
export const openLink = (code: string, meta: Meta) => opened(unpack(code), meta, 'This link is damaged or incomplete, so there’s no plan to open. Ask for it again.')
export const openFile = (file: File, meta: Meta) =>
  opened(file.size > MOST.text ? Promise.reject(new Error('too long')) : file.text().then(JSON.parse), meta, 'That file isn’t a saved plan.')
