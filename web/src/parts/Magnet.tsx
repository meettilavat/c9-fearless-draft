import { usePortrait } from '../lib/portraits'
import { vars } from '../lib/style'

interface Props {
  name: string
  size?: number
  gone?: boolean
  planned?: boolean // highlighted: the coach wants this one
  count?: number // stage games, printed under the magnet
  tip?: string
  order?: number // position in the strike animation
  label?: string // what a click does; also makes it a button
  disabled?: boolean
  onClick?: () => void
}

/** A champion, everywhere in the app: a round magnet, struck through once it's gone. */
export function Magnet({ name, size = 28, gone, planned, count, tip, order = 0, label, disabled, onClick }: Props) {
  const url = usePortrait(name)
  const face = (
    <span className="magnet" data-gone={gone || undefined} data-planned={planned || undefined} style={vars({ size: `${size}px`, order })}>
      <span className="face">{url ? <img src={url} alt="" draggable={false} /> : name.replace(/[^A-Za-z]/g, '').slice(0, 2)}</span>
    </span>
  )
  const body = count === undefined ? face : <>{face}<small>{count}</small></>
  if (onClick)
    return (
      <button type="button" className="magnet-button" onClick={onClick} disabled={disabled} aria-label={label ?? name} aria-pressed={planned} data-tip={tip ?? name}>
        {body}
      </button>
    )
  return (
    <span className="magnet-item" role="img" aria-label={gone ? `${name}, gone` : name} data-tip={tip ?? name}>
      {body}
    </span>
  )
}
