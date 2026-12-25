/** One series being prepared or played, plus the coach's changes to line-ups and pools. Everything lives in the browser. */
import { createContext, useContext, type Dispatch } from 'react'
import type { ByRole, Edits, Kind, Level, Meta, PlanData, Role, Side, Strength, Team, Who } from './api'
import { undoChanges, withChanges, type PoolChanges } from './pools.ts'

export type BestOf = 1 | 3 | 5
export interface Game {
  usSide: Side
  usFirst: boolean | null // null: pick order not decided yet
  steps: string[] // champions in draft order; '' is a missed ban
}
export interface Aim { role: Role; strength: Strength }
export interface Series {
  us: string
  them: string
  bestOf: BestOf
  games: Game[]
  target: Aim | null | 'best' // null: draft normally. 'best': whoever is easiest to run dry, until the coach chooses
  wants: Record<number, Record<Kind, string[]>> // game number -> champions the coach put in the plan
  rehearsal?: number // the other team drafts by itself, with this luck. Left out: the coach enters what they do
}
export interface Plan {
  series: Series
  edits: Edits
}
export interface Work extends Plan {
  shelf: Record<string, Series> // other matchups, so switching opponent never loses work
}
export interface Saved extends Work {
  version: 2
  mine?: Work // the coach's own work, set aside while they look at a plan someone sent
  offer?: Plan // a plan from a link or a file, until the coach says what to do with it
  cleared?: { what: string; before: Series } // drafts the coach has just thrown away, so they can get them back
  pasted?: { changes: PoolChanges; before: Edits['pools'] } // the last paste, so it can be undone
}

export type Action =
  | { type: 'teams'; us: string; them: string }
  | { type: 'bestOf'; bestOf: BestOf }
  | { type: 'target'; target: Series['target'] }
  | { type: 'want'; game: number; kind: Kind; champion: string }
  | { type: 'setup'; game: number; usSide?: Side; usFirst?: boolean | null }
  | { type: 'place'; game: number; at: number; champion: string }
  | { type: 'undo'; game: number; to?: number } // to: how many steps stay
  | { type: 'clear'; game: number }
  | { type: 'rehearse'; seed: number | null } // null: enter what the other team does by hand
  | { type: 'again' } // the whole rehearsal once more
  | { type: 'lineup'; team: string; role: Role; player: string | null }
  | { type: 'pool'; player: string; champion: string; level: Level | null }
  | { type: 'resetPool'; player: string }
  | { type: 'disable'; champion: string } // and allow it again the second time
  | { type: 'restart' }
  | { type: 'paste'; changes: PoolChanges }
  | { type: 'pasted'; undo: boolean }
  | { type: 'cleared'; undo: boolean }
  | { type: 'offer'; plan: Plan }
  | { type: 'answer'; open: boolean }
  | { type: 'mine'; keep: boolean }
  | { type: 'stored'; saved: Saved }

const freshGames = (): Game[] => Array.from({ length: 5 }, (_, i) => ({ usSide: i % 2 ? 'red' : 'blue', usFirst: null, steps: [] }))
export const newSeries = (us: string, them: string, bestOf: BestOf = 5): Series => ({
  us, them, bestOf, games: freshGames(), target: 'best', wants: {},
})

/** Drafted again, a rehearsal shouldn't go the same way. */
const otherLuck = (s: Series): Series => (s.rehearsal === undefined ? s : { ...s, rehearsal: (s.rehearsal + 1) % 2 ** 32 })

const keyOf = (s: Series) => `${s.us} ${s.them}`
const allOf = ({ series, shelf }: Work): Record<string, Series> => ({ ...shelf, [keyOf(series)]: series })

/** Whether there is anything in it that a coach would miss. */
const started = ({ games, wants, target }: Series) =>
  target !== 'best' || Object.values(wants).some((w) => w.pick.length + w.ban.length) || JSON.stringify(games) !== JSON.stringify(freshGames())
const hasWork = (w: Work) =>
  Object.values(allOf(w)).some(started) || [...Object.values(w.edits.lineups), ...Object.values(w.edits.pools), w.edits.disabled ?? []].some((x) => Object.keys(x).length > 0)

/** An empty list leaves no trace, so a plan without disabled champions is the same request it always was. */
const withDisabled = ({ disabled: _old, ...edits }: Edits, disabled: string[]): Edits => (disabled.length ? { ...edits, disabled: [...new Set(disabled)].sort() } : edits)

/** What the coach would lose of their own by keeping a plan someone sent. */
export function replaced(mine: Work, now: Work) {
  const own = allOf(mine)
  const differ = <T extends object>(theirs: Record<string, T>, ours: Record<string, T>) =>
    Object.keys(theirs).filter((k) => ours[k] && Object.keys(ours[k]).length && JSON.stringify(theirs[k]) !== JSON.stringify(ours[k]))
  return {
    plans: differ(allOf(now), own).filter((k) => started(allOf(now)[k]) && started(own[k])).map((k) => own[k]),
    lineups: differ(now.edits.lineups, mine.edits.lineups),
    pools: differ(now.edits.pools, mine.edits.pools),
  }
}

export function reduce(state: Saved, a: Action): Saved {
  const next = reopened(state, change(state, a), a)
  const what = a.type === 'clear' ? `game ${a.game}` : a.type === 'restart' || a.type === 'again' ? 'the whole series' : ''
  if (what && state.series.games.some((g) => g.steps.length)) return { ...next, cleared: { what, before: state.series } }
  if (!next.cleared || next.series === state.series) return next
  const { cleared: _old, ...rest } = next // the series went on, and bringing the old one back would undo that
  return rest
}

const other = (g: Game) => !(g.usFirst ?? true)

/** A rehearsal settles who picks first in the next game once a draft is over. If that draft is opened again, so is the question. */
function reopened(before: Saved, next: Saved, a: Action): Saved {
  if (before.series.rehearsal === undefined || !(a.type === 'undo' || a.type === 'clear' || a.type === 'setup')) return next
  const was = before.series.games[a.game - 1], now = next.series.games[a.game - 1]
  if (!isDone(was) || isDone(now)) return next
  const games = next.series.games.map((g, i) => (i === a.game && !g.steps.length && g.usFirst === other(was) ? { ...g, usFirst: null } : g))
  return { ...next, series: { ...next.series, games } }
}

function change(state: Saved, a: Action): Saved {
  const { series, edits } = state
  const withSeries = (patch: Partial<Series>): Saved => ({ ...state, series: { ...series, ...patch } })
  const withGame = (n: number, change: (g: Game) => Partial<Game>) =>
    withSeries({ games: series.games.map((g, i) => (i === n - 1 ? { ...g, ...change(g) } : g)) })
  switch (a.type) {
    case 'teams': {
      const shelf = { ...state.shelf, [keyOf(series)]: series }
      return { ...state, shelf, series: shelf[`${a.us} ${a.them}`] ?? newSeries(a.us, a.them, series.bestOf) }
    }
    case 'bestOf':
      return withSeries({ bestOf: a.bestOf })
    case 'target':
      return withSeries({ target: a.target })
    case 'want': {
      const mine = series.wants[a.game] ?? { pick: [], ban: [] }
      const has = mine[a.kind].includes(a.champion)
      const next = has ? mine[a.kind].filter((c) => c !== a.champion) : [...mine[a.kind], a.champion]
      return withSeries({ wants: { ...series.wants, [a.game]: { ...mine, [a.kind]: next } } })
    }
    case 'setup':
      return withGame(a.game, (g) => {
        const usFirst = a.usFirst === undefined ? g.usFirst : a.usFirst
        const turned = series.rehearsal !== undefined && (usFirst ?? true) !== (g.usFirst ?? true) // then what they did would be ours
        return { usSide: a.usSide ?? g.usSide, usFirst, steps: turned ? [] : g.steps }
      })
    case 'place': {
      const next = withGame(a.game, (g) => ({
        steps: a.at < g.steps.length ? g.steps.map((c, i) => (i === a.at ? a.champion : c)) : [...g.steps, a.champion],
      }))
      // In a rehearsal the other team picks first in the next game, as in the simulator. The plan for it wants to know that now.
      const drafted = next.series.games[a.game - 1], { steps } = drafted, alternate = series.rehearsal !== undefined && a.at === steps.length - 1 && steps.length === 20
      const games = next.series.games.map((g, i) => (alternate && i === a.game && g.usFirst === null ? { ...g, usFirst: other(drafted) } : g))
      return alternate ? { ...next, series: { ...next.series, games } } : next
    }
    case 'undo':
      return withGame(a.game, (g) => ({ steps: g.steps.slice(0, a.to ?? -1) }))
    case 'clear':
      return { ...state, series: otherLuck(withGame(a.game, () => ({ steps: [] })).series) }
    case 'rehearse': {
      const { rehearsal: _old, ...byHand } = series
      return { ...state, series: a.seed === null ? byHand : { ...byHand, rehearsal: a.seed } }
    }
    case 'again':
      return { ...state, series: otherLuck({ ...series, games: freshGames() }) }
    case 'lineup': {
      const { [a.role]: _old, ...rest } = edits.lineups[a.team] ?? {}
      const next = a.player ? { ...rest, [a.role]: a.player } : rest
      return { ...state, edits: { ...edits, lineups: { ...edits.lineups, [a.team]: next } } }
    }
    case 'pool': {
      const { [a.champion]: _old, ...rest } = edits.pools[a.player] ?? {}
      const next = a.level ? { ...rest, [a.champion]: a.level } : rest
      return { ...state, edits: { ...edits, pools: { ...edits.pools, [a.player]: next } } }
    }
    case 'resetPool': {
      const { [a.player]: _old, ...pools } = edits.pools
      return { ...state, edits: { ...edits, pools } }
    }
    case 'disable': {
      const now = edits.disabled ?? []
      return { ...state, edits: withDisabled(edits, now.includes(a.champion) ? now.filter((c) => c !== a.champion) : [...now, a.champion]) }
    }
    case 'restart':
      return { ...state, series: newSeries(series.us, series.them, series.bestOf) }
    case 'paste':
      return { ...state, edits: { ...edits, pools: withChanges(edits.pools, a.changes) }, pasted: { changes: a.changes, before: edits.pools } }
    case 'pasted': {
      const { pasted, ...rest } = state
      return a.undo && pasted ? { ...rest, edits: { ...edits, pools: withChanges(edits.pools, undoChanges(pasted.changes, pasted.before, edits.pools)) } } : rest
    }
    case 'cleared': {
      const { cleared, ...rest } = state
      return a.undo && cleared ? { ...rest, series: cleared.before } : rest
    }
    case 'offer':
      return state.mine || hasWork(state) ? { ...state, offer: a.plan } : { version: 2, ...a.plan, shelf: {} }
    case 'answer': {
      const { offer, ...rest } = state
      return a.open && offer ? { version: 2, ...offer, shelf: {}, mine: state.mine ?? { series, shelf: state.shelf, edits } } : rest
    }
    case 'mine': {
      const { mine } = state
      if (!mine) return state
      if (!a.keep) return { version: 2, ...mine }
      const sent = Object.fromEntries(Object.entries(allOf(state)).filter(([, s]) => started(s)))
      const { [keyOf(series)]: current = series, ...shelf } = { ...allOf(mine), ...sent }
      const both = { lineups: { ...mine.edits.lineups, ...edits.lineups }, pools: { ...mine.edits.pools, ...edits.pools } }
      return { version: 2, series: current, shelf, edits: withDisabled(both, [...(mine.edits.disabled ?? []), ...(edits.disabled ?? [])]) }
    }
    case 'stored':
      return { ...a.saved, offer: state.offer }
  }
}

// ---- what the pages need to know about a series ----

export interface Step { action: Kind; who: Who; side: Side }

/** Who does what at each of the 20 steps of this game. */
export function stepsOf(meta: Meta, game: Game): Step[] {
  const usFirst = game.usFirst ?? true
  return meta.draft_order.map(({ action, who }) => {
    const us = (who === 'first') === usFirst
    return { action, who: us ? 'us' : 'them', side: us === (game.usSide === 'blue') ? 'blue' : 'red' }
  })
}

export const isDone = (game: Game) => game.steps.length === 20

/** Games at the start of the series whose drafts are complete. */
export function playedGames(series: Series) {
  const n = series.games.slice(0, series.bestOf).findIndex((g) => !isDone(g))
  return n < 0 ? series.bestOf : n
}

const drafted = (meta: Meta, game: Game, kind: Kind, who?: Who) =>
  stepsOf(meta, game).flatMap((s, i) => (s.action === kind && game.steps[i] && (!who || s.who === who) ? [game.steps[i]] : []))

export const picksOf = (meta: Meta, game: Game, who?: Who) => drafted(meta, game, 'pick', who)

const bansOf = (meta: Meta, game: Game) => ({ us: drafted(meta, game, 'ban', 'us'), them: drafted(meta, game, 'ban', 'them') })

/** Champions Fearless takes out of game `n`: everything picked before it. */
export const lockedBefore = (meta: Meta, series: Series, n: number) =>
  series.games.slice(0, n - 1).flatMap((g) => picksOf(meta, g))

/** What later games have picked already. A coach who changes an earlier draft can't pick those there any more. */
export const pickedAfter = (meta: Meta, series: Series, n: number) => series.games.slice(n, series.bestOf).flatMap((g) => picksOf(meta, g))

/** Champions that make no sense in one place of the coach's plan because of the others: picked in another game, or both picked and banned. */
export function clashes({ wants, bestOf }: Series, game: number, kind: Kind): Set<string> {
  const games = Object.entries(wants).filter(([g]) => +g <= bestOf)
  return new Set(games.flatMap(([g, w]) =>
    +g === game ? w[kind === 'pick' ? 'ban' : 'pick'] : kind === 'pick' ? [...w.pick, ...(+g > game ? w.ban : [])] : +g < game ? w.pick : []))
}

/** What both teams banned in each game before game `n`. Teams often repeat a ban. */
export const bansBefore = (meta: Meta, series: Series, n: number) => series.games.slice(0, n - 1).map((g) => bansOf(meta, g))

/** Whether we pick first, as far as anybody knows: null until it's decided or a draft has begun, which is ours to open if nobody said otherwise. */
export const picksFirst = (g?: Game) => g?.usFirst ?? (g?.steps.length ? true : null)

/** What the server needs to know about a series after `n` games. */
export function planRequest(meta: Meta, series: Series, edits: Edits, n = playedGames(series)) {
  const next = picksFirst(series.games[n])
  return {
    us: series.us,
    them: series.them,
    best_of: series.bestOf,
    played: series.games.slice(0, n).map((g) => ({ us: picksOf(meta, g, 'us'), them: picksOf(meta, g, 'them'), bans: bansOf(meta, g) })),
    wants: Object.fromEntries(Object.entries(series.wants).filter(([g, w]) => +g > n && +g <= series.bestOf && w.pick.length + w.ban.length)),
    first: next === null ? null : next ? 'us' : 'them',
    edits,
  }
}

/** The player this plan goes after. Falls back to nobody when we don't know enough about them. */
export function aimOf(series: Series, plan: PlanData): Aim | null {
  const t = series.target
  if (t === 'best') return plan.targets.length ? { role: plan.targets[0].role, strength: 'lean' } : null
  return t && plan.boards[`${t.role}:${t.strength}`] ? t : null
}

// ---- saving ----

const KEY = 'fearless.series'
/** Each set of matches has its own teams and players, so each has its own saved work. */
const keyFor = ({ data: { source } }: Meta) => (source === 'public' ? KEY : `${KEY}.${source}`)

function read(key: string, meta: Meta): Saved | null {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null')
    if (isSaved(saved)) return isSaved({ version: 2, ...saved.mine }) && knows(saved.mine!.series, meta) ? saved : { ...saved, mine: undefined }
  } catch {
    /* unreadable or blocked storage */
  }
  return null
}

function stored(meta: Meta): Saved | null {
  const saved = read(keyFor(meta), meta)
  if (saved) return knows(saved.series, meta) ? saved : elsewhere(saved, meta)
  const old = read(KEY, meta) // everything used to be in one place
  return old && knows(old.series, meta) ? old : null
}

/** A team can leave the list, with an update for example. Its series waits on the shelf, and the coach's other work stays. */
const elsewhere = (saved: Saved, meta: Meta): Saved => {
  const { [`${meta.us} ${meta.them}`]: series = newSeries(meta.us, meta.them), ...shelf } = allOf(saved)
  return { ...saved, series, shelf }
}

export const restore = (meta: Meta): Saved =>
  stored(meta) ?? { version: 2, series: newSeries(meta.us, meta.them), shelf: {}, edits: { lineups: {}, pools: {} } }

/** Links open in a new tab, so Fearless is often open twice. Both tabs show the same, or one would write over the other's work. */
export function follow(meta: Meta, tell: (saved: Saved) => void) {
  const listen = (e: StorageEvent) => {
    const saved = e.key === keyFor(meta) && stored(meta)
    if (saved) tell(saved)
  }
  window.addEventListener('storage', listen)
  return () => window.removeEventListener('storage', listen)
}

export function store(meta: Meta, { offer: _offer, pasted: _pasted, cleared: _cleared, ...saved }: Saved) {
  try {
    localStorage.setItem(keyFor(meta), JSON.stringify(saved))
  } catch {
    /* private browsing: the series lasts until the tab closes */
  }
}

/** Only for what this app stored itself. Files and links go through readPlan, which checks everything. */
function isSaved(x: unknown): x is Saved {
  const s = x as Saved | null
  return s?.version === 2 && !!s.series?.us && !!s.series.them && s.series.games?.length === 5 && !!s.shelf && !!s.edits?.pools && !!s.edits?.lineups
}

const knows = ({ us, them }: Series, meta: Meta) => [us, them].every((id) => meta.teams.some((t) => t.id === id))

// ---- context ----

export interface AppState extends Saved {
  meta: Meta
  us: Team
  them: Team
  dispatch: Dispatch<Action>
  editPlayer: (team: string, role: Role) => void
  pastePools: (from?: { team: string; role: Role }) => void // from: the player it was opened for
}
export const AppContext = createContext<AppState | null>(null)

export function useApp() {
  const app = useContext(AppContext)
  if (!app) throw new Error('useApp needs the app state')
  return app
}

/** The current line-up of a team: reported or last played, with the coach's changes on top. */
export function lineupOf(meta: Meta, edits: Edits, team: Team): ByRole<{ id: string; name: string }> {
  const changed = Object.entries(edits.lineups[team.id] ?? {}).map(([role, id]) => [
    role,
    { id, name: id.startsWith('new:') ? id.slice(4) : (meta.players.find((p) => p.id === id)?.name ?? id) },
  ])
  return { ...team.lineup, ...Object.fromEntries(changed) }
}
