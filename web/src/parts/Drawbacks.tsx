import type { PlanData } from '../lib/api'
import { ifTheySeeIt, price, useCounter } from '../lib/counter'
import type { Aim } from '../lib/series'
import { Fresh } from './controls'

/** What speaks against a plan: the price one of our own players pays, and what the other team can do about it. */
export function Drawbacks({ plan, aim }: { plan: PlanData; aim: Aim }) {
  const counter = useCounter(plan, aim), cost = price(plan, aim)
  return (
    <>
      {cost && <p>{cost}</p>}
      <Fresh query={counter}>
        {counter.data ? <p>{ifTheySeeIt(plan, counter.data)}</p>
          : !counter.error && <p className="hint">Working out what happens if the other team sees it coming</p>}
      </Fresh>
    </>
  )
}
