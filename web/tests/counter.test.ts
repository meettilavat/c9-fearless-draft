import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { PlanData } from '../src/lib/api.ts'
import { ifTheySeeIt, isAbout, price, type CounterData } from '../src/lib/counter.ts'

const plan = {
  late: [3, 4, 5], best_of: 5,
  teams: [{ id: 't0', name: 'Copper Foxes', players: [{ role: 'jungle', player: 'Anvil' }] },
    { id: 't3', name: 'Lantern Row', players: [{ role: 'top', player: 'Fiddle' }, { role: 'mid', player: 'Goblet' }] }],
  targets: [{ role: 'top', normal: 0.9, lean: 0.95, commit: 1, cost: { lean: null, commit: null } },
    { role: 'mid', normal: 0.3, lean: 0.452, commit: 0.8, cost: { lean: null, commit: { role: 'jungle', more: 0.054, most_in: [1, 2] } } }],
} as unknown as PlanData
const say = (answer: Partial<CounterData>, of = plan) =>
  ifTheySeeIt(of, { them: 't3', role: 'mid', strength: 'commit', from: 3, runs: 2000, answered: 0.214, next: null, ...answer })

test('what is left of the plan, and whom to go after then', () => {
  assert.equal(say({ next: { role: 'top', from: 4, normal: 0.42, off: 0.71 } }),
    'If the other team sees it coming and uses its first pick on one of Goblet’s champions from game 3 on, the 80% drops to 21%, less than the 30% without a plan. '
    + 'Then go after Fiddle: off comfort 71% of the time in games 4 and 5, instead of 42%.')
  assert.match(say({ strength: 'lean', answered: 0.12 }), /from game 3 on, the 45% drops to 12%, less than the 30% without a plan\.$/)
})

test('a plan that keeps at least half of what it gains', () => {
  assert.equal(say({ answered: 0.55 }), 'Even if the other team sees it coming and uses its first pick on one of Goblet’s champions from game 3 on, it’s still 55%.')
  assert.match(say({ answered: 0.54 }), /^If the other team .* the 80% drops to 54%\.$/)
})

test('games that are left once we have seen it', () => {
  const next = { role: 'top', normal: 0.42, off: 0.71 } as const
  assert.match(say({ next: { ...next, from: 3 }, from: 2 }, { ...plan, late: [2, 3], best_of: 3 }), /from game 2 on.* of the time in game 3, instead of 42%\.$/)
  assert.match(say({ from: 5 }, { ...plan, late: [5] }), /on one of Goblet’s champions, the 80% drops to 21%, less than the 30% without a plan\.$/) // the last game: no "from … on"
})

test('the price has a name, or there is none', () => {
  assert.equal(price(plan, { role: 'mid', strength: 'commit' }), 'The price: Anvil is off comfort 5 points more often, most of all in games 1 and 2.')
  assert.equal(price(plan, { role: 'mid', strength: 'lean' }), '')
  const [, mid] = plan.targets
  const evenly = { ...plan, targets: [{ ...mid, cost: { ...mid.cost, commit: { ...mid.cost.commit!, most_in: [] } } }] }
  assert.match(price(evenly, { role: 'mid', strength: 'commit' }), /5 points more often\.$/)
})

test('an answer about the plan before says nothing about this one', () => {
  const answer: CounterData = { them: 't3', role: 'mid', strength: 'lean', from: 3, runs: 2000, answered: 0.2, next: null }
  assert.ok(isAbout(answer, plan, { role: 'mid', strength: 'lean' }))
  for (const other of [undefined, { ...answer, them: 't1' }, { ...answer, role: 'bot' as const }, { ...answer, strength: 'commit' as const }])
    assert.ok(!isAbout(other, plan, { role: 'mid', strength: 'lean' }))
})
