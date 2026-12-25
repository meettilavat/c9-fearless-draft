import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Advice, Kind, Meta, PlanData } from '../src/lib/api.ts'
import { lastChoice, needsRanking, ranked, rowsOf, wishOf } from '../src/lib/lookahead.ts'
import { clashes, newSeries, pickedAfter, picksOf, planRequest, reduce, stepsOf, type Action, type Aim, type Saved, type Series } from '../src/lib/series.ts'
import { openLink, pack, readPlan, toSend } from '../src/lib/share.ts'
import { search } from '../src/lib/search.ts'
import { CHAMPIONS } from './league.ts'

const meta = {
  teams: ['t0', 't3'].map((id) => ({ id, name: id, lineup: {} })), us: 't0', them: 't3', players: [],
  champions: CHAMPIONS.map((name) => ({ name })),
  draft_order: 'BBBBBBPPPPPPBBBBPPPP'.split('').map((a, i) => ({ action: a === 'B' ? 'ban' : 'pick', who: [0, 2, 4, 6, 9, 10, 13, 15, 17, 18].includes(i) ? 'first' : 'second' })),
} as unknown as Meta
const edits = { lineups: {}, pools: {} }
const start = (series: Partial<Series> = {}): Saved => ({ version: 2, shelf: {}, edits, series: { ...newSeries('t0', 't3'), ...series } })
const after = (state: Saved, ...actions: Action[]) => actions.reduce(reduce, state)
/** Game `n`, from its first step up to `to`. */
const draft = (state: Saved, n: number, to = 20) =>
  after(state, ...CHAMPIONS.slice(n * 20, n * 20 + to).map((champion, at): Action => ({ type: 'place', game: n, at, champion })))

// ---- rehearsing: the other team drafts by itself ----

test('a rehearsal is switched on with its own luck, and off without a trace', () => {
  const state = start(), on = after(state, { type: 'rehearse', seed: 7 })
  assert.equal(on.series.rehearsal, 7)
  assert.deepEqual(after(on, { type: 'rehearse', seed: null }), state)
})

test('drafted again, the other team doesn’t do the same again', () => {
  const state = draft(start({ rehearsal: 2 ** 32 - 1, target: { role: 'mid', strength: 'lean' }, wants: { 2: { pick: ['Azir'], ban: [] } } }), 1, 8)
  const cleared = after(state, { type: 'clear', game: 1 })
  assert.deepEqual([cleared.series.games[0].steps, cleared.series.rehearsal], [[], 0]) // the seeds go round, the server takes 32 bits
  const again = after(draft(state, 2, 3), { type: 'again' })
  assert.deepEqual(again.series, { ...state.series, games: newSeries('t0', 't3').games, rehearsal: 0 }) // the plan stays
  const byHand = after(draft(start(), 1, 8), { type: 'clear', game: 1 })
  assert.ok(!('rehearsal' in byHand.series))
})

test('undo goes back one step, or as far as it is told', () => {
  const state = draft(start({ rehearsal: 1 }), 1, 9)
  assert.equal(after(state, { type: 'undo', game: 1 }).series.games[0].steps.length, 8)
  assert.deepEqual(after(state, { type: 'undo', game: 1, to: 6 }).series.games[0].steps, state.series.games[0].steps.slice(0, 6))
  assert.equal(after(state, { type: 'undo', game: 1, to: 0 }).series.games[0].steps.length, 0)
})

test('back to our last decision', () => {
  const steps = stepsOf(meta, { usSide: 'blue', usFirst: true, steps: [] }) // ours are 0, 2, 4, 6, 9, 10, ...
  assert.deepEqual([0, 1, 2, 3, 9, 10, 11].map((n) => lastChoice(steps, n)), [null, 0, 0, 2, 6, 9, 10])
  assert.equal(lastChoice(stepsOf(meta, { usSide: 'blue', usFirst: false, steps: [] }), 1), null) // only they have moved
})

test('who picks first can’t change under what the other team did by itself', () => {
  const turn: Action = { type: 'setup', game: 1, usFirst: false }, side: Action = { type: 'setup', game: 1, usSide: 'red' }
  const alone = draft(start({ rehearsal: 1 }), 1, 5), byHand = draft(start(), 1, 5)
  assert.equal(after(alone, turn).series.games[0].steps.length, 0)
  assert.equal(after(alone, side).series.games[0].steps.length, 5) // the side makes no difference to who does what
  assert.equal(after(byHand, turn).series.games[0].steps.length, 5) // by hand, the coach may have started with the wrong team
})

test('in a rehearsal the other team picks first in the next game, unless that is settled', () => {
  const next = (state: Saved, n = 1) => draft(state, n).series.games[n].usFirst
  assert.equal(next(start({ rehearsal: 1 })), false)
  assert.equal(next(draft(start({ rehearsal: 1 }), 1), 2), true)
  assert.equal(next(after(start({ rehearsal: 1 }), { type: 'setup', game: 2, usFirst: true })), true)
  assert.equal(next(start()), null) // by hand, the coach says when they know
  assert.equal(draft(start({ rehearsal: 1 }), 1, 19).series.games[1].usFirst, null)
  const last = draft(draft(draft(draft(draft(start({ rehearsal: 1 }), 1), 2), 3), 4), 5)
  assert.equal(planRequest(meta, last.series, edits).played.length, 5)
})

test('a rehearsal survives a link, and plans from before there were any still open', async () => {
  const plan = { series: draft(start({ rehearsal: 4_294_967_295 }), 1, 11).series, edits }
  assert.deepEqual(await openLink(await pack(toSend(plan, meta)), meta), plan)
  const { rehearsal: _none, ...older } = plan.series
  assert.deepEqual(readPlan(toSend({ series: older, edits }, meta), meta).series, older)
  for (const rehearsal of [-1, 1.5, 2 ** 32, 'x', null]) assert.throws(() => readPlan(toSend({ series: { ...older, rehearsal } as Series, edits }, meta), meta))
})

// ---- what the plan wants from our next step ----

const POOL = ['Gnar', 'Jax', 'Ornn', 'Sett', 'Rumble', 'Kled'] // Rumble: we don't know if our player has it. Sett: only a game or two. Kled: nobody of ours
const order = POOL.slice(0, 5).map((champion) => ({ champion, can: champion === 'Rumble' ? null : true, comfort: !['Rumble', 'Sett'].includes(champion) }))
const lean: Aim = { role: 'top', strength: 'lean' }, all: Aim = { role: 'top', strength: 'commit' }

/** The plan from game `n` on, with what its sheet has for that game. */
function sheet(n: number, take: string[], ban: string[]) {
  const board = { take: [take.map((c) => [c, 1])], ban: [ban.map((c) => [c, 0.5])] }
  return {
    games: [1, 2, 3, 4, 5].slice(n - 1), late: [3, 4, 5].filter((g) => g >= n), bans: { lean: 1, commit: 3 },
    teams: [{ id: 't0', players: [] }, { id: 't3', players: [{ role: 'top', champions: POOL.map((champion) => ({ champion })) }] }],
    targets: [{ role: 'top', order }],
    boards: { none: { take: [[]], ban: board.ban }, 'top:lean': board, 'top:commit': board },
  } as unknown as PlanData
}
const wish = (plan: PlanData | undefined, action: Kind, { aim = lean, wants = {}, pick = [], ban = [], gone = [] }: {
  aim?: Aim | null; wants?: Series['wants']; pick?: string[]; ban?: string[]; gone?: string[]
} = {}) => wishOf(plan, aim, plan?.games[0] ?? 1, action, wants, { pick, ban }, new Set([...pick, ...ban, ...gone]))

test('our pick: what the plan has for this game, then down the list, then from its top', () => {
  const plan = sheet(1, ['Jax'], ['Vi'])
  assert.deepEqual(wish(plan, 'pick'), { own: [], theirs: ['Jax', 'Ornn', 'Rumble', 'Gnar'], other: [], planned: ['Jax'], take: ['Jax'], keep: [], done: [] })
  const next = wish(plan, 'pick', { gone: ['Jax', 'Gnar'] })
  assert.deepEqual([next.theirs, next.planned, next.take], [['Ornn', 'Rumble'], [], ['Jax']])
  assert.deepEqual(wish(sheet(1, ['Sett'], []), 'pick').theirs, ['Sett', 'Rumble', 'Gnar', 'Jax', 'Ornn']) // when the plan itself has nothing better
})

test('one of theirs per game is enough', () => {
  const { theirs, done, planned } = wish(sheet(1, ['Jax'], []), 'pick', { pick: ['Vi', 'Ornn'] })
  assert.deepEqual([theirs, done, planned], [[], ['Ornn'], []])
})

test('the coach’s own plan comes first, and what they save for later stays out', () => {
  const wants = { 1: { pick: ['Vi', 'Ornn'], ban: ['Rumble'] }, 3: { pick: ['Gnar'], ban: [] } }
  const pick = wish(sheet(1, ['Ornn'], []), 'pick', { wants })
  assert.deepEqual([pick.own, pick.theirs, pick.keep], [['Vi', 'Ornn'], ['Ornn', 'Jax'], ['Gnar']])
  assert.deepEqual(wish(sheet(1, ['Ornn'], []), 'pick', { wants, pick: ['Jax'] }).theirs, ['Ornn']) // even a second one, if they want it
  const ban = wish(sheet(1, ['Ornn'], ['Azir']), 'ban', { wants })
  assert.deepEqual([ban.own, ban.other, ban.keep], [['Rumble'], ['Azir'], ['Vi', 'Ornn', 'Ornn']])
})

test('early bans are the plan’s for this game, and never what we mean to pick', () => {
  const early = wish(sheet(2, ['Jax'], ['Vi', 'Kled', 'Azir']), 'ban', { ban: ['Vi'] })
  assert.deepEqual([early.theirs, early.other, early.keep], [[], ['Kled', 'Azir'], ['Jax']])
  const rows = rowsOf('ban', ['Kled', 'Azir', 'Jax', 'Gnar', 'Rell', 'Bard', 'Ahri'].map(advice), early, POOL)
  assert.deepEqual(rows.today.map(name), ['Kled', 'Azir', 'Gnar', 'Rell', 'Bard'])
  assert.deepEqual(wish(sheet(2, ['Jax'], ['Vi']), 'ban', { pick: ['Ornn'] }).keep, []) // we have one of theirs, so Jax isn't ours to save
})

test('late bans: as many at the target as the plan has, then the rest of its bans', () => {
  const plan = sheet(4, ['Jax'], ['Kled', 'Vi', 'Gnar'])
  const first = wish(plan, 'ban')
  assert.deepEqual([first.theirs, first.other], [['Kled', 'Gnar'], ['Vi']])
  const second = wish(plan, 'ban', { ban: ['Kled'] })
  assert.deepEqual([second.theirs, second.other, second.done], [[], ['Vi', 'Gnar'], ['Kled']])
  assert.deepEqual(wish(plan, 'ban', { gone: ['Kled', 'Gnar'] }).theirs, ['Ornn']) // somebody else banned it: the next on the list, but not the one we want
  assert.deepEqual(wish(plan, 'ban', { aim: all, ban: ['Kled'] }).theirs, ['Gnar', 'Ornn'])
  assert.deepEqual(wish(plan, 'ban', { ban: ['Rumble'], wants: { 4: { pick: [], ban: ['Rumble'] } } }).theirs, ['Kled', 'Gnar']) // the coach's own ban comes on top
})

test('nobody to go after, or no plan yet: only what the coach wants', () => {
  const wants = { 1: { pick: ['Vi'], ban: ['Zac'] } }
  for (const [plan, aim] of [[sheet(1, ['Jax'], ['Azir']), null], [undefined, lean]] as const) {
    const pick = wish(plan, 'pick', { aim, wants }), ban = wish(plan, 'ban', { aim, wants })
    assert.deepEqual([pick.own, pick.theirs, ban.own, ban.theirs, ban.other], [['Vi'], [], ['Zac'], [], plan ? ['Azir'] : []])
  }
})

const advice = (champion: string) => ({ champion, role: POOL.includes(champion) ? 'top' : 'jungle' }) as Advice
const name = (a: Advice) => a.champion

test('five rows, at most three of them the target’s, and nothing twice', () => {
  const pick = wish(sheet(1, ['Jax'], []), 'pick', { wants: { 1: { pick: ['Vi'], ban: [] }, 2: { pick: ['Azir'], ban: [] } } })
  const rows = rowsOf('pick', ['Vi', 'Jax', 'Ornn', 'Rumble', 'Gnar', 'Azir', 'Ahri', 'Kled', 'Bard'].map(advice), pick, POOL)
  assert.deepEqual([rows.own, rows.theirs, rows.today].map((part) => part.map(name)), [['Vi'], ['Jax', 'Ornn', 'Rumble'], ['Ahri']])
  const none = rowsOf('pick', ['Vi', 'Ahri', 'Bard', 'Kled', 'Rell', 'Sona', 'Zac'].map(advice), wish(sheet(1, ['Jax'], []), 'pick', { pick: ['Ornn'] }), POOL)
  assert.deepEqual([none.theirs.length, none.today.map(name)], [0, ['Vi', 'Ahri', 'Bard', 'Kled', 'Rell']])
})

test('a player with a champion in the coach’s plan doesn’t get one of the target’s too', () => {
  const role = (champion: string, role: string) => ({ champion, role }) as Advice
  const wants = { 3: { pick: ['Kennen'], ban: ['Rumble'] } }
  const could = [role('Kennen', 'top'), role('Jax', 'top'), role('Ornn', 'jungle'), role('Gnar', 'top'), role('Ahri', 'mid')]
  const pick = wish(sheet(3, [], []), 'pick', { wants }), rows = rowsOf('pick', could, pick, POOL)
  assert.deepEqual([rows.own.map(name), rows.theirs.map(name), rows.today.map(name)], [['Kennen'], ['Ornn'], ['Ahri']])
  // One of theirs that the coach planned is what this player takes, and the others are there in case it's gone.
  const own = wish(sheet(3, ['Jax'], []), 'pick', { wants: { 3: { pick: ['Jax'], ban: [] } } })
  assert.deepEqual(rowsOf('pick', could, own, POOL).theirs.map(name), ['Jax', 'Ornn', 'Gnar'])
  // For a ban, the role is that of their player. The coach's own ban there doesn't rule out another one.
  const ban = wish(sheet(3, ['Jax'], ['Ornn']), 'ban', { wants })
  assert.deepEqual(rowsOf('ban', [role('Rumble', 'top'), role('Ornn', 'top')], ban, POOL).theirs.map(name), ['Rumble', 'Ornn'])
})

test('once the plan’s champion is gone, what the others do now decides', () => {
  const [there, gone] = [[], ['Jax']].map((gone) => wish(sheet(1, ['Jax'], []), 'pick', { gone }))
  const rows = (w: typeof gone) => rowsOf('pick', w.theirs.map(advice), w, POOL).theirs
  assert.deepEqual([needsRanking(rows(there), there), needsRanking(rows(gone), gone)], [false, true])
  assert.equal(needsRanking(rows(gone).slice(0, 1), gone), false) // nothing to compare
  const own = wish(sheet(1, ['Gnar'], []), 'pick', { gone: ['Jax'], wants: { 1: { pick: ['Jax', 'Gnar'], ban: [] } } })
  assert.equal(needsRanking(rows(own), own), false) // the coach's other choice comes first

  const options = ['Gnar', 'Ornn', 'Rumble'].map((champion) => ({ champion, off: 0.5, clear: true, same: true }))
  assert.deepEqual(rows(gone).map(name), ['Ornn', 'Rumble', 'Gnar'])
  assert.deepEqual(ranked(rows(gone), { options }).map(name), ['Gnar', 'Ornn', 'Rumble'])
  assert.deepEqual(ranked(rows(gone), { options: options.slice(0, 1) }).map(name), ['Gnar', 'Ornn', 'Rumble']) // the look-ahead left two out
  for (const ahead of [undefined, { options: [] }]) assert.deepEqual(ranked(rows(gone), ahead).map(name), ['Ornn', 'Rumble', 'Gnar'])
})

// ---- nothing a coach typed gets lost, and no plan breaks the rule ----

test('a cleared draft or series comes back, until the series goes on', () => {
  const state = draft(draft(start(), 1), 2, 7)
  for (const action of [{ type: 'clear', game: 1 }, { type: 'restart' }, { type: 'again' }] as Action[]) {
    const cleared = after(state, action)
    assert.deepEqual(after(cleared, { type: 'cleared', undo: true }), state)
    assert.deepEqual(after(cleared, { type: 'cleared', undo: false }), after(state, action, { type: 'cleared', undo: false }))
    const on = after(cleared, { type: 'place', game: 1, at: 0, champion: CHAMPIONS[70] })
    assert.ok(!on.cleared)
  }
  assert.ok(!after(start(), { type: 'restart' }).cleared) // nothing was lost
})

test('an earlier draft can’t take what a later one has picked', () => {
  const { series } = draft(draft(start(), 1), 2)
  assert.deepEqual(pickedAfter(meta, series, 1), picksOf(meta, series.games[1]))
  assert.deepEqual(pickedAfter(meta, series, 2), [])
})

test('the coach’s own plan can’t pick a champion twice, or pick and ban it', () => {
  const { series } = after(start(), { type: 'want', game: 2, kind: 'pick', champion: 'Ambessa' }, { type: 'want', game: 3, kind: 'ban', champion: 'Vi' })
  const out = (game: number, kind: Kind) => [...clashes(series, game, kind)]
  assert.deepEqual([out(1, 'pick'), out(1, 'ban')], [['Ambessa', 'Vi'], []]) // banning it before we want it costs us nothing later
  assert.deepEqual([out(2, 'pick'), out(2, 'ban')], [['Vi'], ['Ambessa']])
  assert.deepEqual([out(3, 'pick'), out(3, 'ban')], [['Ambessa', 'Vi'], ['Ambessa']])
})

test('the names coaches use find the champion', () => {
  const all = ['Jarvan IV', 'Miss Fortune', 'Kha’Zix', 'Twisted Fate', 'Rakan', 'Soraka', 'Viktor', 'Vi'].map((name) => ({ name }))
  const first = (typed: string) => search(all, typed)[0]?.name
  assert.deepEqual(['j4', 'mf', 'k6', 'tf', 'raka', 'victor', 'vi'].map(first), ['Jarvan IV', 'Miss Fortune', 'Kha’Zix', 'Twisted Fate', 'Soraka', 'Viktor', 'Vi'])
})

// ---- who picks first ----

test('a draft that has begun doesn’t decide who picks first', () => {
  const begun = draft(start(), 1, 3)
  assert.equal(begun.series.games[0].usFirst, null)
  assert.equal(planRequest(meta, begun.series, edits).first, 'us') // we took the first step, so for now we do
  assert.deepEqual(after(begun, { type: 'undo', game: 1, to: 0 }).series, start().series)
})

test('opening a rehearsed draft again opens the question for the next game too', () => {
  const done = draft(start({ rehearsal: 1 }), 1)
  assert.equal(done.series.games[1].usFirst, false)
  for (const action of [{ type: 'undo', game: 1 }, { type: 'clear', game: 1 }, { type: 'setup', game: 1, usFirst: false }] as Action[])
    assert.equal(after(done, action).series.games[1].usFirst, null, action.type)
  assert.equal(after(done, { type: 'setup', game: 1, usSide: 'red' }).series.games[1].usFirst, false) // nothing was opened
  assert.equal(after(draft(done, 2, 4), { type: 'undo', game: 1 }).series.games[1].usFirst, false) // it's being drafted already
})
