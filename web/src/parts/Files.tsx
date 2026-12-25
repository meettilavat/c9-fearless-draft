import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import type { PlanData } from '../lib/api'
import { useLeftOut } from '../lib/champions'
import { useApp } from '../lib/series'
import { openFile, pack, planText, samePlan, toSend } from '../lib/share'

/** Everything that takes the plan out of the app, or brings one in: print, and a menu with a link, text for a chat and a file. */
export function Files({ plan, waiting }: { plan: PlanData; waiting: boolean }) { // waiting: the plan on screen is still the one before the last change
  const { meta, series, edits, us, them, dispatch } = useApp()
  const leftOut = useLeftOut()
  const input = useRef<HTMLInputElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [said, setSaid] = useState<{ text: string; copy?: string }>() // shown where the menu was, until the next click elsewhere
  const say = (text: string, copy?: string) => {
    setSaid({ text, copy })
    setOpen(true)
    menu.current?.querySelector('button')?.focus() // the button that was clicked is about to go
  }
  const close = () => {
    setSaid(undefined)
    setOpen(false)
  }
  const sent = useMemo(() => toSend({ series, edits }, meta), [series, edits, meta])
  const [ready, setReady] = useState<{ sent: object; code: string | null }>()
  useEffect(() => {
    void pack(sent).catch(() => null).then((code) => setReady({ sent, code })) // before the click: Safari only lets a page copy during it
  }, [sent])
  useEffect(() => {
    if (!open) return
    const elsewhere = (e: Event) => {
      if (!(e.target instanceof Node && menu.current?.contains(e.target))) close()
    }
    const events = ['pointerdown', 'focusin']
    events.forEach((name) => document.addEventListener(name, elsewhere))
    return () => events.forEach((name) => document.removeEventListener(name, elsewhere))
  }, [open])
  const closeOnEscape = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || !open) return
    close()
    menu.current?.querySelector('button')?.focus()
  }
  const copy = async (what: string, done: string) => {
    const copied = await navigator.clipboard?.writeText(what).then(() => true, () => false)
    if (copied) say(done)
    else say('This browser doesn’t let Fearless copy. Copy it from here:', what)
  }
  const link = async () => {
    const code = ready?.sent === sent ? ready.code : await pack(sent).catch(() => null)
    if (!code) return say('This browser can’t make links. Save the plan to a file instead.')
    const { origin, pathname, host, hostname } = window.location
    const where = /^(localhost|127\.)/.test(hostname) ? ` It opens where Fearless is running at ${host}.` : ''
    await copy(`${origin}${pathname}#/shared/${code}`, `Link copied. Anyone who has it can see the pools and drafts in it.${where}`)
  }
  const save = () => {
    close()
    const url = URL.createObjectURL(new Blob([JSON.stringify(sent, null, 2)], { type: 'application/json' }))
    const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-')
    Object.assign(document.createElement('a'), { href: url, download: `plan-${slug(us.name)}-${slug(them.name)}.json` }).click()
    setTimeout(() => URL.revokeObjectURL(url), 60_000) // some browsers are still reading it
  }
  const bring = async (file?: File) => {
    if (!file) return
    try {
      const saved = await openFile(file, meta)
      if (samePlan(saved, { series, edits }, meta)) say('That’s the plan you’re looking at.')
      else dispatch({ type: 'offer', plan: saved })
    } catch (e) {
      say((e as Error).message)
    }
  }
  return (
    <div className="files">
      <button type="button" className="main" disabled={waiting} onClick={() => window.print()}>Print</button>
      <div className="menu" ref={menu} onKeyDown={closeOnEscape}>
        <button type="button" aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}>Share</button>
        {open && !said && (
          <div className="popover">
            <button type="button" onClick={() => void link()}>Copy a link</button>
            <button type="button" disabled={waiting} onClick={() => void copy(planText(plan, series, edits.disabled, leftOut), 'Copied. Paste it into a chat.')}>Copy as text</button>
            <button type="button" onClick={save}>Save to a file</button>
            <button type="button" onClick={() => { close(); input.current?.click() }}>Open a saved plan</button>
          </div>
        )}
        <div role="status">
          {said && (
            <div className="popover said">
              <p>{said.text}</p>
              {said.copy && <textarea aria-label="To copy" readOnly rows={5} value={said.copy} onFocus={(e) => e.target.select()} />}
            </div>
          )}
        </div>
      </div>
      <input ref={input} type="file" accept="application/json" hidden onChange={(e) => { void bring(e.target.files?.[0]); e.target.value = '' }} />
    </div>
  )
}
