import type { Kind, Side } from '../lib/api'
import { vars } from '../lib/style'
import { Magnet } from './Magnet'

export interface LaneStep { action: Kind; side: Side; champion?: string; planned?: boolean; tip?: string }

const PHASES = [['First bans', 0, 6], ['First picks', 6, 6], ['Second bans', 12, 4], ['Second picks', 16, 4]] as const
/** Grid column of a step: a name column first, and a gap between phases. */
const column = (i: number) => 2 + i + PHASES.filter(([, from]) => from > 0 && i >= from).length

/** A draft as two lanes, blue above red, read left to right in the order things happen. */
export function Lanes({ steps, names, current, onSelect }: {
  steps: LaneStep[]
  names: Record<Side, string>
  current?: number
  onSelect?: (step: number) => void
}) {
  return (
    <div className="lanes-scroll">
      <div className="lanes">
        {PHASES.map(([name, from, size]) => <span key={name} className="phase" style={{ gridColumn: `${column(from)} / span ${size}` }}>{name}</span>)}
        {(['blue', 'red'] as const).map((side) => (
          <span key={side} className="lane-name" data-side={side}><b>{names[side]}</b><small>{side} side</small></span>
        ))}
        <i className="lane blue" />
        <i className="lane red" />
        {steps.map((s, i) => {
          const what = `${i + 1}, ${s.side} ${s.action}`
          const size = s.action === 'pick' ? 52 : 38
          const body = s.champion
            ? <Magnet name={s.champion} size={size} gone={s.action === 'ban'} planned={s.planned} tip={s.tip ?? s.champion} />
            : <span className="slot" style={vars({ size: `${size}px` })}>{s.champion === '' ? 'none' : i + 1}</span>
          const cell = { gridColumn: column(i), gridRow: s.side === 'blue' ? 2 : 3 }
          return onSelect ? (
            <button key={i} type="button" className="step" style={cell} data-side={s.side} aria-current={i === current ? 'step' : undefined}
              disabled={s.champion === undefined && i !== current} aria-label={`${what}: ${s.champion || 'open'}`} onClick={() => onSelect(i)}>
              {body}
            </button>
          ) : <span key={i} className="step" style={cell} data-side={s.side} aria-label={what}>{body}</span>
        })}
      </div>
    </div>
  )
}
