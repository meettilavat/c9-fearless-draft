import { Fragment, useRef, useState } from 'react'
import { useApp } from '../lib/series'
import { either } from '../lib/share'
import { ChampionPicker } from './controls'
import { Magnet } from './Magnet'

/** Champions Riot has taken out of pro play for now. Set here once, and nothing in the app picks, bans or suggests them. */
export function Disabled() {
  const { edits, dispatch } = useApp()
  const [adding, setAdding] = useState(false)
  const plus = useRef<HTMLButtonElement>(null)
  const off = edits.disabled ?? []
  const allow = (champion: string) => {
    dispatch({ type: 'disable', champion })
    plus.current?.focus() // the magnet is gone, and the keyboard mustn't start again at the top of the page
  }
  const close = () => {
    setAdding(false)
    plus.current?.focus()
  }
  return (
    <div className="disabled" role="group" aria-labelledby="disabled">
      <span id="disabled">Disabled champions</span>
      {off.map((c) => <Magnet key={c} name={c} size={36} gone label={`Allow ${c} again`} tip={`${c}\nDisabled. Click to allow it again`} onClick={() => allow(c)} />)}
      <button ref={plus} type="button" className="add" aria-expanded={adding} aria-label="Add a disabled champion" onClick={() => setAdding(!adding)}>+</button>
      {off.length > 0 && <small>Neither team can pick or ban {either(off)}.</small>}
      {adding && (
        <div className="popover">
          <ChampionPicker autoFocus all label="Disabled champion" exclude={new Set(off)} onPick={(champion) => dispatch({ type: 'disable', champion })} onClose={close} />
          <p className="hint">Riot sometimes takes a champion out of pro play for a while. Then neither team can pick or ban it.</p>
        </div>
      )}
    </div>
  )
}

/** The same list for the draft, where a champion that turns up after all has to be back in a second. */
export function DisabledHere() {
  const { edits, dispatch } = useApp()
  if (!edits.disabled) return null
  return (
    <small>
      Disabled:{' '}
      {edits.disabled.map((c, i) => (
        <Fragment key={c}>
          {i > 0 && ', '}
          <button type="button" className="plain" aria-label={`Allow ${c} again`} data-tip={`${c} is disabled\nClick to allow it again`} onClick={() => dispatch({ type: 'disable', champion: c })}>{c}</button>
        </Fragment>
      ))}
    </small>
  )
}
