import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Meta, PlanData, Role } from '../src/lib/api.ts'
import { follow, newSeries, planRequest, reduce, replaced, restore, stepsOf, store, type Plan, type Saved } from '../src/lib/series.ts'
import { openFile, openLink, pack, planText, readPlan, toSend, unpack } from '../src/lib/share.ts'
import { CHAMPIONS, known } from './league.ts'

const ROLES: Role[] = ['top', 'jungle', 'mid', 'bot', 'support']
const lineup = (who: 'us' | 'them') => Object.fromEntries(known.people.filter((p) => p.who === who).map(({ id, name, role }) => [role, { id, name }]))
const team = (id: string, name: string, line: object) => ({ id, name, league: 'Demo League', games: 100, last_played: null, roster: null, lineup: line })
const meta = {
  teams: [
    team('t0', 'Copper Foxes', lineup('us')), team('t3', 'Lantern Row', lineup('them')),
    team('t1', 'Paper Kites', Object.fromEntries(ROLES.map((role, i) => [role, { id: `p${5 + i}`, name: known.others[i] }]))),
  ],
  us: 't0', them: 't3',
  champions: CHAMPIONS.map((name) => ({ name })), data: { source: 'public' },
  players: [...known.people.map(({ id, name, role }) => ({ id, name, role })), ...known.others.map((name, i) => ({ id: `p${i < 10 ? 5 + i : 10 + i}`, name, role: ROLES[i % 5] }))],
  draft_order: 'BBBBBBPPPPPPBBBBPPPP'.split('').map((a, i) => ({ action: a === 'B' ? 'ban' : 'pick', who: [0, 2, 4, 6, 9, 10, 13, 15, 17, 18].includes(i) ? 'first' : 'second' })),
  comfort_games: 3,
} as unknown as Meta

/** Two drafted games, a third under way, changes to line-ups and pools: what a plan looks like in the middle of a series. */
function busy(): Plan {
  const series = newSeries('t0', 't3')
  series.games[0] = { usSide: 'blue', usFirst: true, steps: CHAMPIONS.slice(0, 20) }
  series.games[1] = { usSide: 'red', usFirst: false, steps: CHAMPIONS.slice(20, 40).map((c, i) => (i === 2 ? '' : c)) }
  series.games[2] = { usSide: 'blue', usFirst: null, steps: CHAMPIONS.slice(40, 45) }
  series.target = { role: 'mid', strength: 'commit' }
  series.wants = { 3: { pick: ['Azir', "K'Sante"], ban: ['Rell'] }, 4: { pick: [], ban: ['Dr. Mundo'] } }
  const pool = (from: number, n: number) => Object.fromEntries(CHAMPIONS.slice(from, from + n).map((c, i) => [c, (['main', 'ready', 'off'] as const)[i % 3]]))
  return {
    series,
    edits: {
      lineups: { t0: { top: 'new:Rookie Guy' }, t3: { mid: 'p7' } }, pools: { 'new:Rookie Guy': pool(5, 12), p1: pool(30, 9), p7: pool(50, 14), p18: pool(80, 6) },
      disabled: ['Teemo', 'Yone'],
    },
  }
}
const saved = (plan: Plan = { series: newSeries('t0', 't3'), edits: { lineups: {}, pools: {} } }): Saved => ({ version: 2, shelf: {}, ...plan })
const copy = <T>(x: T): T => JSON.parse(JSON.stringify(x))
const DAMAGED = /damaged or incomplete/, OTHER = /other match data/

// ---- links that work ----

test('a link brings back exactly the plan it was made from', async () => {
  const plan = busy(), code = await pack(toSend(plan, meta))
  assert.match(code, /^1[\w-]+$/) // nothing in it needs escaping
  assert.deepEqual(await openLink(code, meta), plan)
})

test('so does an empty plan, and one for a single game', async () => {
  const empty = { series: newSeries('t0', 't3', 1), edits: { lineups: {}, pools: {} } }
  assert.deepEqual(await openLink(await pack(toSend(empty, meta)), meta), empty)
})

test('a full plan still fits in a chat message', async () => {
  const plan = busy()
  plan.series.games = plan.series.games.map((g, i) => ({ ...g, steps: CHAMPIONS.slice(i * 20, i * 20 + 20) }))
  const code = await pack(toSend(plan, meta))
  assert.ok(code.length < 1900, `${code.length} characters`)
})

test('what a chat adds to the end of a link does no harm', async () => {
  const plan = busy(), code = await pack(toSend(plan, meta))
  for (const tail of [')', '.', '>', '”', '?utm_source=chat', '%20']) assert.deepEqual(await openLink(code + tail, meta), plan)
})

test('a draft can have a champion that is newer than the match data', async () => {
  const plan = busy()
  plan.series.games[0].steps[7] = 'Teemo'
  assert.deepEqual(await openLink(await pack(toSend(plan, meta)), meta), plan)
  for (const name of CHAMPIONS) {
    plan.series.games[0].steps = [name]
    readPlan(toSend(plan, meta), meta) // and every other name passes
  }
})

test('plans from before there was a list of disabled champions still open, and are sent as they were', async () => {
  const { disabled: _, ...edits } = busy().edits, old = { ...busy(), edits }
  assert.deepEqual(Object.keys(toSend(old, meta).edits), ['lineups', 'pools'])
  assert.deepEqual(await openLink(await pack({ version: 2, ...old }), meta), old)
  const link = '1eJzF0DEOwjAUA9C7eP4DArHkAKwMjKhDq5oSKU2q_B8Yqty9SlkY2dgs68mDV7yY1acIdxQos6fCrSgKBztAYE_OLZ8gGKh2fcCdBVM_N3lv9OZHwmEIhRAUvfisBhdLCAI1Lg12Vb5s5vgr_dNsJ7A-T7RmqQbBu4_W3qlVwNHvGcFHlmWvBUtK4SPqBpc4c28' // made back then
  assert.deepEqual(await openLink(link, meta), { series: newSeries('t0', 't3'), edits: { lineups: {}, pools: {} } })
})

test('a list of disabled champions is checked like everything else', () => {
  const read = (disabled: unknown) => readPlan({ version: 2, ...busy(), edits: { ...busy().edits, disabled } }, meta).edits.disabled
  assert.deepEqual(read(['Yone', 'Akshan']), ['Akshan', 'Yone']) // always in order, so the same list is the same plan
  assert.equal(read([]), undefined)
  for (const bad of [['yone'], ['Yone', 'Yone'], ['Yone', ''], ['<b>Yone</b>'], 'Yone', { Yone: true }, CHAMPIONS.slice(0, 41)]) assert.throws(() => read(bad))
})

test('names in any alphabet survive', async () => {
  const plan = busy()
  plan.edits = { lineups: { t0: { mid: 'new:베이비 Ø' } }, pools: { 'new:베이비 Ø': { "Kai'Sa": 'main' } } }
  assert.deepEqual(await openLink(await pack(toSend(plan, meta)), meta), plan)
})

test('only what belongs to the matchup is sent', () => {
  const plan = busy()
  plan.edits.pools.p10 = { Jayce: 'main' } // a player of a third team
  plan.edits.pools.p0 = { Jayce: 'main' } // replaced by the rookie, so not in the line-up
  plan.edits.pools.p2 = {}
  plan.edits.lineups.t1 = { top: 'p20' }
  assert.deepEqual(toSend(plan, meta).edits, busy().edits)
})

// ---- links that don't ----

test('a link that was cut off anywhere is refused', async () => {
  const code = await pack(toSend(busy(), meta))
  for (let n = 0; n < code.length; n += 7) await assert.rejects(openLink(code.slice(0, n), meta), DAMAGED, `cut at ${n} of ${code.length}`)
})

test('a link with any letter changed is refused', async () => {
  const code = await pack(toSend(busy(), meta))
  for (let n = 0; n < code.length - 1; n += 11) { // the last letter can have bits to spare, which mean nothing
    const other = code[n] === 'A' ? 'B' : 'A'
    await assert.rejects(openLink(code.slice(0, n) + other + code.slice(n + 1), meta), DAMAGED, `letter ${n}`)
  }
})

test('nonsense, other versions and oversized links are refused', async () => {
  for (const code of ['', '1', '2abc', 'hello', '1!!!!', '%', '1' + 'A'.repeat(50), '1' + 'A'.repeat(20_000), '__proto__', '1' + btoa('{"version":2}')]) await assert.rejects(openLink(code, meta), DAMAGED, code.slice(0, 20))
})

test('a small link that unpacks to something huge is stopped early', async () => {
  const bomb = await pack({ version: 2, junk: 'x'.repeat(11_000_000) })
  assert.ok(bomb.length < 16_000, `${bomb.length} characters`)
  const start = performance.now()
  await assert.rejects(unpack(bomb), /too long/)
  assert.ok(performance.now() - start < 250)
})

test('a plan from other match data says so', async () => {
  const elsewhere = (change: (p: ReturnType<typeof copy<Plan>>) => void) => {
    const plan = copy(busy())
    change(plan)
    return pack({ version: 2, ...plan })
  }
  await assert.rejects(openLink(await elsewhere((p) => (p.series.them = '47961')), meta), OTHER)
  await assert.rejects(openLink(await elsewhere((p) => (p.edits.lineups.t0.mid = '20131')), meta), OTHER)
})

/** Every way to put `value` in place of one field, at any depth. */
function* spoiled(x: unknown, value: unknown): Generator {
  if (typeof x !== 'object' || x === null) return
  for (const key of Object.keys(x)) {
    const put = (v: unknown) => Object.assign(Array.isArray(x) ? [...x] : { ...x }, { [key]: v })
    yield put(value)
    for (const inner of spoiled((x as Record<string, unknown>)[key], value)) yield put(inner)
  }
}

/** Everything the pages work out from a plan before they ask the server. */
function use(plan: Plan) {
  const state = saved(plan)
  assert.equal(plan.series.games.length, 5)
  plan.series.games.forEach((g) => assert.equal(stepsOf(meta, g).length, 20))
  planRequest(meta, plan.series, plan.edits)
  toSend(plan, meta)
  assert.deepEqual(readPlan(copy({ version: 2, ...plan }), meta), plan) // what came in once comes in again
  return state
}

test('any field of the wrong kind is refused, or does no harm', () => {
  let refused = 0, taken = 0
  for (const value of [null, true, false, 0, -1, 2, 1e99, '', 'x', 'constructor', '__proto__', [], {}, [[]], ['x'], { x: 1 }, 'x'.repeat(5000), Array(500).fill('Jayce')])
    for (const x of spoiled(toSend(busy(), meta), value)) {
      let plan: Plan
      try {
        plan = readPlan(x, meta)
      } catch {
        refused++
        continue
      }
      use(plan)
      taken++
    }
  assert.ok(refused > 2000 && taken < 100, `${refused} refused, ${taken} taken`)
})

test('keys that mean something to JavaScript stay out', () => {
  const text = JSON.stringify(toSend(busy(), meta))
  for (const key of ['__proto__', 'constructor', 'toString'])
    for (const place of ['"pools":{', '"lineups":{', '"wants":{', '"p1":{']) {
      const x = JSON.parse(text.replace(place, `${place}${JSON.stringify(key)}:{"polluted":"main"},`))
      assert.throws(() => readPlan(x, meta))
    }
  assert.equal(({} as Record<string, unknown>).polluted, undefined)
})

test('names of new players are cut to size and lose hidden characters', () => {
  const plan = busy()
  const id = `new:  Roo\u202Ekie\n\u0000 ${'😀'.repeat(60)}`
  plan.edits = { lineups: { t0: { top: id } }, pools: { [id]: { Jayce: 'main' } } }
  const read = readPlan(JSON.parse(JSON.stringify({ version: 2, ...plan })), meta), name = read.edits.lineups.t0.top!
  assert.equal([...name].length, 44)
  assert.match(name, /^new:Rookie 😀+$/u)
  assert.deepEqual(read.edits.pools, { [name]: { Jayce: 'main' } })
  encodeURIComponent(name) // fails on half a character
})

test('the rules of a draft hold', () => {
  const refused = (change: (p: Plan) => void) => {
    const plan = busy()
    change(plan)
    assert.throws(() => readPlan({ version: 2, ...plan }, meta))
  }
  refused((p) => (p.series.games[0].steps[7] = '')) // a pick can't be missed
  refused((p) => (p.series.games[0].steps[7] = p.series.games[0].steps[0])) // one champion twice in a game
  refused((p) => p.series.games[0].steps.push('Zyra'))
  for (const name of ['jayce', '<b>Jayce</b>', 'Jayce\n', 'J'.repeat(31), ' Jayce', 'https://x.y']) refused((p) => (p.series.games[2].steps = [name]))
  refused((p) => p.series.games.pop())
  refused((p) => (p.series.them = p.series.us))
  refused((p) => (p.series.wants[3].pick = CHAMPIONS.slice(0, 21)))
})

// ---- files ----

test('a saved file opens again, also from before there were links', async () => {
  const plan = busy(), file = (x: unknown) => new File([typeof x === 'string' ? x : JSON.stringify(x, null, 2)], 'plan.json')
  assert.deepEqual(await openFile(file(toSend(plan, meta)), meta), plan)
  assert.deepEqual(await openFile(file({ version: 2, ...plan, shelf: {} }), meta), plan)
  for (const x of ['', 'not a plan', '[]', 'null', '{"version":2}', '[' .repeat(100_000), ' '.repeat(300_000)]) await assert.rejects(openFile(file(x), meta), /isn’t a saved plan/)
})

// ---- nobody's work gets lost ----

test('someone without work of their own sees the plan at once', () => {
  const next = reduce(saved(), { type: 'offer', plan: busy() })
  assert.deepEqual(next, saved(busy()))
})

test('someone with work is asked first, and gets everything back', () => {
  const own = { ...saved({ series: { ...newSeries('t0', 't1'), target: null }, edits: { lineups: {}, pools: { p1: { Vi: 'off' } } } }), shelf: { 't3 t0': { ...newSeries('t3', 't0'), target: null } } }
  const asked = reduce(own, { type: 'offer', plan: busy() })
  assert.deepEqual({ ...asked, offer: undefined }, { ...own, offer: undefined })
  assert.deepEqual(reduce(asked, { type: 'answer', open: false }), own)
  const open = reduce(asked, { type: 'answer', open: true })
  assert.deepEqual([open.series, open.edits], [busy().series, busy().edits])
  assert.deepEqual(reduce(open, { type: 'mine', keep: false }), own)
  // even after another plan, and after changing teams in the meantime
  const second = reduce(reduce(reduce(open, { type: 'teams', us: 't0', them: 't1' }), { type: 'offer', plan: busy() }), { type: 'answer', open: true })
  assert.deepEqual(reduce(second, { type: 'mine', keep: false }), own)
})

test('keeping a plan adds it to the work that was there', () => {
  const own = saved({ series: { ...newSeries('t0', 't1'), target: null }, edits: { lineups: { t1: { top: 'p20' } }, pools: { p1: { Vi: 'off' }, p2: { Azir: 'main' } } } })
  const open = reduce(reduce(own, { type: 'offer', plan: busy() }), { type: 'answer', open: true })
  assert.deepEqual(replaced(open.mine!, open), { plans: [], lineups: [], pools: ['p1'] })
  const kept = reduce(open, { type: 'mine', keep: true })
  assert.equal(kept.mine, undefined)
  assert.deepEqual(kept.series, busy().series)
  assert.deepEqual(kept.shelf, { 't0 t1': own.series })
  assert.deepEqual(kept.edits.pools, { ...own.edits.pools, ...busy().edits.pools })
  assert.deepEqual(kept.edits.lineups, { ...own.edits.lineups, ...busy().edits.lineups })
})

test('for the same matchup it says that the own plan is replaced, but an empty one never replaces it', () => {
  const own = saved({ series: { ...newSeries('t0', 't3'), target: null }, edits: { lineups: {}, pools: {} } })
  const open = reduce(reduce(own, { type: 'offer', plan: busy() }), { type: 'answer', open: true })
  assert.deepEqual(replaced(open.mine!, open).plans, [own.series])
  assert.deepEqual(reduce(open, { type: 'mine', keep: true }).series, busy().series)
  const other = { series: { ...newSeries('t0', 't1'), target: null }, edits: { lineups: {}, pools: {} } } satisfies Plan
  const looking = reduce(reduce(reduce(own, { type: 'offer', plan: other }), { type: 'answer', open: true }), { type: 'teams', us: 't0', them: 't3' })
  assert.deepEqual(replaced(looking.mine!, looking).plans, [])
  const kept = reduce(looking, { type: 'mine', keep: true })
  assert.deepEqual([kept.series, kept.shelf], [own.series, { 't0 t1': other.series }])
})

test('a champion is disabled once and allowed again, and leaves no trace', () => {
  const twice = ['Yone', 'Akshan', 'Yone'].map((champion) => ({ type: 'disable', champion }) as const)
  const [one, two, less] = twice.map((_, i) => twice.slice(0, i + 1).reduce(reduce, saved()))
  assert.deepEqual([one, two, less].map((s) => s.edits.disabled), [['Yone'], ['Akshan', 'Yone'], ['Akshan']])
  assert.deepEqual(planRequest(meta, two.series, two.edits).edits.disabled, ['Akshan', 'Yone']) // and with that, everything the app asks for
  const none = reduce(less, { type: 'disable', champion: 'Akshan' })
  assert.equal(JSON.stringify(none), JSON.stringify(saved())) // the demo in the browser looks its prepared answers up by the request
})

test('a list of disabled champions is work, and keeping a plan loses neither list', () => {
  const own = reduce(saved(), { type: 'disable', champion: 'Yuumi' })
  const asked = reduce(own, { type: 'offer', plan: busy() })
  assert.deepEqual(asked.offer, busy())
  const open = reduce(asked, { type: 'answer', open: true })
  assert.deepEqual(open.edits.disabled, busy().edits.disabled)
  assert.deepEqual(reduce(open, { type: 'mine', keep: false }).edits, own.edits)
  assert.deepEqual(reduce(open, { type: 'mine', keep: true }).edits.disabled, ['Teemo', 'Yone', 'Yuumi'])
  const neither = reduce(reduce(reduce({ ...own, edits: { lineups: {}, pools: { p1: { Vi: 'off' } } } }, { type: 'offer', plan: { ...busy(), edits: { lineups: {}, pools: {} } } }), { type: 'answer', open: true }), { type: 'mine', keep: true })
  assert.ok(!('disabled' in neither.edits))
})

test('two tabs show the same, so neither writes over the other’s work', () => {
  const disk = new Map<string, string>(), tab = new EventTarget(), told: Saved[] = []
  Object.defineProperty(globalThis, 'window', { value: tab, configurable: true })
  Object.defineProperty(globalThis, 'localStorage', { value: { getItem: (k: string) => disk.get(k) ?? null, setItem: (k: string, v: string) => disk.set(k, v) }, configurable: true })
  const heard = (key: string) => tab.dispatchEvent(Object.assign(new Event('storage'), { key }))
  const stop = follow(meta, (x) => told.push(x))
  store(meta, { ...saved(busy()), offer: busy(), pasted: { changes: {}, before: {} } }) // by the other tab
  const [[key, text]] = disk
  heard('something else')
  assert.equal(told.length, 0)
  heard(key)
  assert.deepEqual(copy(told), [saved(busy())]) // without what is only being asked over there
  store(meta, told[0])
  assert.equal(disk.get(key), text) // and storing it again changes nothing, or the tabs would keep each other busy
  for (const broken of ['', '{', 'null', '{"version":3}']) {
    disk.set(key, broken)
    heard(key)
  }
  stop()
  store(meta, saved())
  heard(key)
  assert.equal(told.length, 1)
  const asking = reduce(saved(), { type: 'stored', saved: told[0] })
  assert.deepEqual(asking, { ...told[0], offer: undefined })
  assert.deepEqual(reduce({ ...saved(), offer: busy() }, { type: 'stored', saved: saved() }).offer, busy()) // a question stays open
})

test('one undo takes a whole paste back', () => {
  const before = saved(busy())
  const after = reduce(before, { type: 'paste', changes: { p1: { Vi: 'main', [Object.keys(before.edits.pools.p1)[0]]: null }, p2: { Azir: 'main' } } })
  assert.deepEqual(after.edits.pools.p2, { Azir: 'main' })
  const back = reduce(after, { type: 'pasted', undo: true })
  assert.deepEqual(back.edits, before.edits)
  assert.equal(back.pasted, undefined)
  assert.deepEqual(reduce(after, { type: 'pasted', undo: false }).edits, after.edits)
})

// ---- text for a chat ----

test('the plan as text says what the sheet shows', () => {
  const order = ['Syndra', 'Azir', 'Viktor', 'Orianna'].map((champion) => ({ champion }))
  const plan = {
    games: [2, 3], late: [3], runs: 400, best_of: 3, played: [], bans: { lean: 1, commit: 3 },
    teams: [{ id: 't0', name: 'Copper Foxes', players: [] }, { id: 't3', name: 'Lantern Row', players: [{ role: 'mid', player: 'Goblet' }] }],
    targets: [{ role: 'mid', order, normal: 0.3, lean: 0.452, commit: 0.6, cost: { lean: null, commit: null } }],
    boards: {
      none: { take: [[], []], next: [], ban: [[['Vi', 0.3]], [['Vi', 0.4]]] },
      'mid:lean': { take: [[['Syndra', 1]], [['Azir', 0.8]]], next: ['Viktor', 'Orianna'], ban: [[['Vi', 0.3], ['Rell', 0.2]], [['Viktor', 0.5], ['Vi', 0.2]]] },
    },
  } as unknown as PlanData
  const series = { ...newSeries('t0', 't3', 3), wants: { 2: { pick: ['Ahri'], ban: [] }, 3: { pick: ['Azir'], ban: ['Zac'] } } }
  assert.equal(planText(plan, series), [
    'Copper Foxes against Lantern Row, best of 3',
    'Go after Goblet (mid): off their comfort champions 45% of the time in game 3 of 400 simulated series, instead of 30%.',
    'Game 2: take Ahri and Syndra, ban Vi and Rell.',
    'Game 3: take Azir, ban Zac, Viktor and Vi.',
    'If a pick is gone, take the next, and once those are gone, Viktor or Orianna.',
  ].join('\n'))
  const last = { ...plan, games: [3], boards: { ...plan.boards, 'mid:lean': { ...plan.boards['mid:lean'], take: [[['Azir', 0.8]]], next: ['Syndra', 'Viktor', 'Orianna'], ban: [[['Vi', 0.2]]] } } } as PlanData
  assert.match(planText(last, series), /\nGame 3: take Azir, ban Zac and Vi\.\nIf Azir is gone, take Syndra, Viktor or Orianna\.$/)
  assert.match(planText({ ...last, boards: { 'mid:lean': { ...last.boards['mid:lean'], next: [] } } } as PlanData, series), /ban Zac and Vi\.$/) // nothing else to take
  assert.match(planText(plan, { ...series, target: null }), /Draft normally/)
  const without = planText(plan, series, ['Ahri', 'Teemo']).split('\n') // Ahri is in the coach's plan, but nobody can take it now
  assert.equal(without[2], 'Game 2: take Syndra, ban Vi and Rell.')
  assert.equal(without.at(-1), 'Disabled: neither team can pick or ban Ahri or Teemo.')
  assert.match(planText(plan, series, [], (c) => c === 'Zac'), /\nGame 3: take Azir, ban Viktor and Vi\.\n[^\n]*$/) // a champion no player has any more
})

// ---- what is still there after a reload ----

/** This browser's storage, with these things in it. */
function disk(what: Record<string, unknown> = {}) {
  const kept = new Map(Object.entries(what).map(([k, v]) => [k, JSON.stringify(v)]))
  Object.defineProperty(globalThis, 'localStorage', { value: { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => kept.set(k, v) }, configurable: true })
  return kept
}
const from = (source: string, teams = meta.teams) => ({ ...meta, teams, data: { source } }) as unknown as Meta

test('a reload brings everything back', () => {
  disk()
  store(meta, saved(busy()))
  assert.deepEqual(copy(restore(meta)), saved(busy()))
  disk()
  assert.deepEqual(restore(meta), saved())
})

test('each set of matches keeps its own work', () => {
  const kept = disk()
  store(from('public'), saved(busy()))
  store(from('demo'), saved())
  assert.deepEqual([...kept.keys()], ['fearless.series', 'fearless.series.demo'])
  assert.deepEqual([copy(restore(from('public'))), copy(restore(from('demo')))], [saved(busy()), saved()])
  disk({ 'fearless.series': saved(busy()) }) // from before they were apart
  assert.deepEqual(copy(restore(from('grid'))), saved(busy()))
  disk({ 'fearless.series': { ...saved(busy()), series: { ...busy().series, us: 'elsewhere' } } })
  assert.deepEqual(restore(from('grid')), saved())
})

test('when a team leaves the list, only its own series goes on the shelf', () => {
  const { series, edits } = busy(), gone = { ...series, them: 'left' }
  disk({ 'fearless.series': { ...saved({ series: gone, edits }), shelf: { 't0 t3': series } } })
  const back = restore(meta)
  assert.deepEqual(copy(back.edits), edits)
  assert.deepEqual([copy(back.series), Object.keys(back.shelf)], [series, ['t0 left']])
})
