/** Following a series: what /api/follow sends, what it adds up to, how to read it, and how fast to show it. */
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Advice, ByRole, Kind, Player, Role, Side, Target } from './api'
import type { BestOf } from './series'

// ---- what the server sends ----

export interface Start {
  kind: 'start'
  series_id: string
  event: string
  stage: string
  date: string
  best_of: BestOf
  us: string
  them: string
  teams: Record<string, { name: string; players: Player[] }>
}
export interface Expect { kind: 'expect'; game: number; step: number; action: Kind; side: Side; top: Advice[] }
export interface Landed {
  kind: 'action'
  game: number
  step: number
  action: Kind
  side: Side
  champion: string // '' is a missed ban
  rank: number | null // null: new to the data that day, so not on the app's list
  about?: Advice // what the app knew about it
  roles?: Record<string, Role> // that team's picks so far: champion -> role
}
export interface NextPlan {
  kind: 'plan'
  game: number
  late: number[]
  targets: Target[] // whom to go after, best first
  players: Record<string, ByRole<string>> // who plays, by team. Not always who began the series
  ours: ByRole<number> // how often our own players would be off comfort
  seconds: number
}
export interface Played { side: Side; role: Role; player: string; champion: string; games_before: number; off: boolean; known: boolean }
export type Message =
  | Start
  | { kind: 'draft'; game: number; blue: string; red: string; first: Side; wait: number | null }
  | Expect
  | Landed
  | { kind: 'back'; game: number; step: number }
  | NextPlan
  | { kind: 'played'; game: number; players: Played[] }
  | { kind: 'result'; game: number; winner: string; score: [number, number]; minutes: number }
  | { kind: 'over'; score: [number, number] }

// ---- what it adds up to ----

export interface Drafted {
  game: number
  blue: string
  red: string
  first: Side
  wait: number | null // seconds since the game before it ended
  again: boolean // the first try at this draft was thrown away
  steps: Landed[]
  expect?: Expect // for the step that's next, or for the one that just came in
  roles: Record<Side, Record<string, Role>>
  played?: Played[]
  winner?: string
}
export interface View {
  start?: Start
  drafts: Drafted[] // one per game, and the last one is on screen
  plan?: NextPlan
  score: [number, number] // us, them
  last?: Message
}
export const blank: View = { drafts: [], score: [0, 0] }

export function apply(v: View, m: Message): View {
  const draft = v.drafts[v.drafts.length - 1]
  const withDraft = (patch: Partial<Drafted>): View => ({ ...v, last: m, drafts: [...v.drafts.slice(0, -1), { ...draft, ...patch }] })
  switch (m.kind) {
    case 'start':
      return { ...v, last: m, start: m }
    case 'draft': {
      const { kind: _, ...game } = m
      const again = v.drafts.length >= m.game
      return { ...v, last: m, plan: undefined, drafts: [...v.drafts.slice(0, m.game - 1), { ...game, again, steps: [], roles: { blue: {}, red: {} } }] }
    }
    case 'expect':
      return withDraft({ expect: m })
    case 'action':
      return withDraft({ steps: [...draft.steps.slice(0, m.step), m], roles: m.roles ? { ...draft.roles, [m.side]: m.roles } : draft.roles })
    case 'back': {
      const steps = draft.steps.slice(0, m.step)
      const still = (side: Side) => Object.fromEntries(Object.entries(draft.roles[side]).filter(([c]) => steps.some((s) => s.champion === c)))
      return { ...withDraft({ steps, roles: { blue: still('blue'), red: still('red') }, played: undefined }), plan: undefined }
    }
    case 'plan':
      return { ...v, last: m, plan: m }
    case 'played':
      return withDraft({ played: m.players })
    case 'result':
      return { ...withDraft({ winner: m.winner }), score: m.score }
    case 'over':
      return { ...v, last: m, score: m.score }
  }
}

export const inTopFive = (s: Landed) => s.rank !== null && s.rank <= 5
export const picksOf = (d: Drafted) => d.steps.filter((s) => s.action === 'pick').map((s) => s.champion)
export const isDecided = (v: View) => !!v.start && Math.max(...v.score) > v.start.best_of / 2

// ---- reading it ----

/** The server answered, but not with a feed. */
class Refused extends Error {
  final = false // our request was wrong, so asking again won't help
}

/** One connection, read to its end. */
async function read(url: string, signal: AbortSignal, take: (found: Message[]) => void) {
  const res = await fetch(url, { signal })
  if (!res.ok) {
    const detail = await res.json().then((j) => j.detail, () => null)
    const refused = new Refused(typeof detail === 'string' ? detail : `The server returned an error (${res.status}).`)
    refused.final = res.status < 500
    throw refused
  }
  const reader = res.body!.getReader()
  const text = new TextDecoder()
  for (let rest = ''; ;) {
    const { done, value } = await reader.read()
    if (done) return
    const events = (rest + text.decode(value, { stream: true })).split('\n\n')
    rest = events.pop()!
    const found = events.flatMap((e) => e.split('\n')).filter((line) => line.startsWith('data: ')).map((line): Message => JSON.parse(line.slice(6)))
    if (found.length) take(found)
  }
}

const pause = (seconds: number, signal: AbortSignal) =>
  new Promise<void>((done) => {
    const timer = setTimeout(done, seconds * 1000)
    signal.addEventListener('abort', () => {
      clearTimeout(timer)
      done()
    })
  })

/** The series followed last, so that a look at the plan doesn't start it over. */
let kept: { url: string; messages: Message[]; at: number } = { url: '', messages: [], at: 0 }
const isOver = (messages: Message[]) => messages[messages.length - 1]?.kind === 'over'

export interface Connection { state: 'opening' | 'open' | 'lost' | 'refused' | 'done'; problem?: string }

/** Every message of a feed so far. A dropped connection is picked up where it stopped. One feed per mounted component. */
export function useFeed(url: string) {
  const [messages, setMessages] = useState(() => (kept.url === url ? kept.messages : []))
  const [connection, setConnection] = useState<Connection>({ state: isOver(messages) ? 'done' : 'opening' })
  const [attempt, setAttempt] = useState(0)
  const all = useRef(messages)
  useEffect(() => {
    if (kept.url !== url) kept = { url, messages: all.current, at: 0 }
    const stop = new AbortController()
    const take = (found: Message[]) => {
      all.current = kept.messages = [...all.current, ...found]
      setMessages(all.current)
      setConnection({ state: isOver(all.current) ? 'done' : 'open' })
    }
    const keepReading = async () => {
      for (let wait = 2; !isOver(all.current); wait = Math.min(wait * 2, 15)) {
        const had = all.current.length // the server numbers its messages from 1, so this is also the last one we have
        let problem = had ? 'The connection to the match feed dropped.' : 'The Fearless server isn’t answering. Start it with “uv run fearless serve”.'
        try {
          await read(`${url}&after=${had}`, stop.signal, take)
        } catch (e) {
          if (e instanceof Refused && e.final) return setConnection({ state: 'refused', problem: e.message })
          if (e instanceof Refused) problem = e.message
        }
        if (stop.signal.aborted || isOver(all.current)) return
        if (all.current.length > had) problem = 'The connection to the match feed dropped.'
        setConnection({ state: 'lost', problem: `${problem} The app keeps trying${all.current.length ? ' to pick it up where it stopped' : ''}.` })
        if (all.current.length > had) wait = 2
        await pause(wait, stop.signal)
        if (stop.signal.aborted) return
      }
    }
    void keepReading()
    return () => stop.abort()
  }, [url, attempt])
  const retry = useCallback(() => {
    setConnection({ state: 'opening' })
    setAttempt((n) => n + 1)
  }, [])
  return { messages, connection, retry }
}

// ---- showing it ----

/** How long each message stays up at normal pace, in milliseconds. One with 0 comes along with the message after it. */
const HOLD: Record<Message['kind'], number> = {
  start: 0, draft: 2500, expect: 1500, action: 1100, back: 1500, plan: 0, played: 7000, result: 6000, over: 0,
}
const PACE = { slow: 2, normal: 1, fast: 0.4 }
export type Pace = keyof typeof PACE

/** Does the page stop at message `n`? Not while a draft is being taken back step by step: that goes by at once. */
const restsOn = (messages: Message[], n: number) => {
  const { kind } = messages[n - 1]
  const undone = (m?: Message) => m?.kind === 'back' || m?.kind === 'draft'
  const undoing = (kind === 'expect' && undone(messages[n])) || (kind === 'back' && undone(messages[n + 1]))
  return HOLD[kind] > 0 && !undoing
}
const forward = (messages: Message[], from: number) => {
  let n = from + 1
  while (n < messages.length && !restsOn(messages, n)) n++
  return Math.min(n, messages.length)
}
const isPlanned = (m: Message) => m.kind === 'plan' || m.kind === 'played'
const toPlan = (messages: Message[], from: number) => {
  const plan = messages.findIndex((m, i) => i >= from && isPlanned(m))
  return plan < 0 ? messages.length : forward(messages, plan)
}
const backward = (messages: Message[], from: number) => {
  let n = from - 1
  while (n > 0 && !restsOn(messages, n)) n--
  return Math.max(n, 0) || from
}

/** How many messages are on screen. A recorded feed arrives all at once, so the page sets the pace, not the server. */
export function useClock(messages: Message[]) {
  const [{ at, furthest }, set] = useState(() => (kept.messages === messages ? { at: kept.at, furthest: kept.at } : { at: 0, furthest: 0 }))
  const [playing, setPlaying] = useState(() => !matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [pace, setPace] = useState<Pace>('normal')
  const [rushing, setRushing] = useState(false) // straight to the plan, as fast as the feed allows
  const since = useRef(0)
  const go = useCallback((n: number) => set((s) => ({ at: n, furthest: Math.max(s.furthest, n) })), [])
  const more = at < messages.length
  const next = !more ? at : rushing ? toPlan(messages, at) : forward(messages, at)
  const hold = at && restsOn(messages, at) ? HOLD[messages[at - 1].kind] * PACE[pace] : 0
  useEffect(() => {
    since.current = performance.now()
    kept.at = at
  }, [at])
  useEffect(() => {
    if (!more || (!playing && !rushing && at > 1)) return // the opening shows even when nothing moves by itself
    const timer = setTimeout(() => {
      go(next)
      if (isPlanned(messages[next - 1])) setRushing(false)
    }, rushing ? 0 : hold - (performance.now() - since.current))
    return () => clearTimeout(timer)
  }, [messages, more, playing, rushing, at, next, hold, go])
  return {
    at, furthest, more, playing, pace, setPace, rushing,
    play: (on: boolean) => {
      setRushing(false)
      setPlaying(on)
    },
    /** Show everything up to and including this message. */
    jump: (index: number) => {
      setRushing(false)
      go(forward(messages, index))
    },
    step: (by: 1 | -1) => {
      setRushing(false)
      setPlaying(false)
      go(by > 0 ? next : backward(messages, at))
    },
    finishDraft: () => setRushing(true),
  }
}
