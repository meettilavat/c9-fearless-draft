import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useChampions, type AnyChampion } from '../lib/champions'
import { pct } from '../lib/format'
import { search } from '../lib/search'
import { vars } from '../lib/style'
import { Magnet } from './Magnet'

/** One choice out of a few, as a row of buttons. */
export function Choice<T extends string | number | boolean | null>({ label, value, options, onChange, hideLabel }: {
  label: string
  value: T
  options: [T, string][]
  onChange: (value: T) => void
  hideLabel?: boolean
}) {
  const name = useId()
  return (
    <fieldset className="choice">
      <legend className={hideLabel ? 'sr' : undefined}>{label}</legend>
      <span>
        {options.map(([v, text]) => (
          <label key={String(v)}>
            <input type="radio" name={name} checked={v === value} onChange={() => onChange(v)} />
            <span>{text}</span>
          </label>
        ))}
      </span>
    </fieldset>
  )
}

/** A share of 100%, drawn as a highlighter stroke under its number. `mark` adds a line to compare with. */
export function Stroke({ value, mark, tip, children }: { value: number; mark?: number; tip?: string; children?: ReactNode }) {
  return (
    <span className="stroke" style={vars({ v: value, at: mark })} data-tip={tip}>
      <b>{children ?? pct(value)}</b>
      {mark !== undefined && <i />}
    </span>
  )
}

/** Type a few letters, press Enter. `all` also finds champions the plan can't use yet, because no player has them. */
export function ChampionPicker({ label, exclude, onPick, onClose, autoFocus, all }: {
  label: string
  exclude?: Set<string>
  onPick: (champion: string) => void
  onClose?: () => void
  autoFocus?: boolean
  all?: boolean
}) {
  const champions = useChampions()
  const [typed, setTyped] = useState('')
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (autoFocus) input.current?.focus()
  }, [autoFocus])
  const found = search(champions, typed).filter((c) => !exclude?.has(c.name))
  const hits = found.filter((c) => all || c.roles).slice(0, 6)
  const pick = (c: AnyChampion) => {
    onPick(c.name)
    setTyped('')
    input.current?.focus()
  }
  const closeOnEscape = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || !onClose) return
    e.stopPropagation()
    e.preventDefault()
    onClose()
  }
  return (
    <div className="picker" onKeyDown={closeOnEscape}>
      <input ref={input} type="search" placeholder={label} aria-label={label} value={typed}
        onChange={(e) => setTyped(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && hits[0] && pick(hits[0])} />
      {typed && (
        <ul>
          {hits.map((c) => (
            <li key={c.name}>
              <button type="button" onClick={() => pick(c)}><Magnet name={c.name} size={26} tip="" />{c.name}</button>
            </li>
          ))}
          {!hits.length && (
            <li className="none">{found.length ? `Nobody has played ${found[0].name} on stage. Add it to a player’s champions first.` : `No champion matches “${typed}”.`}</li>
          )}
        </ul>
      )}
    </div>
  )
}

/** Dims its content while newer data loads, and says so when loading fails. */
export function Fresh({ query, children }: { query: { data?: unknown; loading: boolean; error?: string }; children: ReactNode }) {
  return (
    <div className="fresh" data-loading={(query.loading && query.data !== undefined) || undefined} aria-busy={query.loading}>
      {query.error && <p className="problem" role="alert">{query.error}</p>}
      {children}
    </div>
  )
}
