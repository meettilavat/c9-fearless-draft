import { useEffect, useLayoutEffect, useRef, useState } from 'react'

/** One tooltip for the whole app. Any element with data-tip="Value\nWhat it is" shows it on hover, on focus and on a tap that does nothing else. */
export function Tip() {
  const [at, setAt] = useState<{ text: string; box: DOMRect } | null>(null)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const show = (e: Event) => {
      const el = e.target instanceof Element ? e.target.closest('[data-tip]') : null
      const text = el?.getAttribute('data-tip')
      setAt(el && text ? { text, box: el.getBoundingClientRect() } : null)
    }
    const hide = () => setAt(null)
    const press = (e: Event) => ((e as PointerEvent).pointerType === 'touch' && !(e.target as Element).closest('button, a, label') ? show : hide)(e)
    const own = (fn: (e: Event) => void) => (e: Event) => (e.target as Element).closest('[data-tip]') && fn(e) // a tap also moves the focus between other things
    const events: [string, (e: Event) => void][] = [['pointerover', show], ['focusin', own(show)], ['focusout', own(hide)], ['scroll', hide], ['pointerdown', press]]
    events.forEach(([name, fn]) => document.addEventListener(name, fn, true))
    return () => events.forEach(([name, fn]) => document.removeEventListener(name, fn, true))
  }, [])
  useLayoutEffect(() => {
    const tip = ref.current
    if (!tip || !at) return
    const { width, height } = tip.getBoundingClientRect()
    const x = at.box.left + at.box.width / 2 - width / 2
    const above = at.box.top - height - 8
    tip.style.left = `${Math.max(8, Math.min(x, document.documentElement.clientWidth - width - 8))}px`
    tip.style.top = `${above > 8 ? above : at.box.bottom + 8}px`
  }, [at])
  if (!at) return null
  const [head, ...rest] = at.text.split('\n')
  return (
    <div ref={ref} className="tip" aria-hidden="true">
      <b>{head}</b>
      {rest.map((line) => <span key={line}>{line}</span>)}
    </div>
  )
}
