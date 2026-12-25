import { useEffect, useMemo, useRef, useState } from 'react'
import type { PlanData } from '../lib/api'
import { useApp } from '../lib/series'
import { openFile, pack, planText, samePlan, toSend } from '../lib/share'

/** Everything that takes the plan out of the app, or brings one in: print, a link, text for a chat, a file. */
export function Files({ plan }: { plan: PlanData }) {
  const { meta, series, edits, us, them, dispatch } = useApp()
  const input = useRef<HTMLInputElement>(null)
  const [said, setSaid] = useState<{ text: string; copy?: string }>()
  const sent = useMemo(() => toSend({ series, edits }, meta), [series, edits, meta])
  const [ready, setReady] = useState<{ sent: object; code: string | null }>()
  useEffect(() => {
    void pack(sent).catch(() => null).then((code) => setReady({ sent, code })) // before the click: Safari only lets a page copy during it
  }, [sent])
  const copy = async (what: string, done: string) => {
    const copied = await navigator.clipboard?.writeText(what).then(() => true, () => false)
    setSaid(copied ? { text: done } : { text: 'This browser doesn’t let Fearless copy. Copy it from here:', copy: what })
  }
  const link = async () => {
    const code = ready?.sent === sent ? ready.code : await pack(sent).catch(() => null)
    if (!code) return setSaid({ text: 'This browser can’t make links. Save the plan to a file instead.' })
    const { origin, pathname, host, hostname } = window.location
    const where = /^(localhost|127\.)/.test(hostname) ? ` It opens where Fearless is running at ${host}.` : ''
    await copy(`${origin}${pathname}#/shared/${code}`, `Link copied. Anyone who has it can see the pools and drafts in it.${where}`)
  }
  const save = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(sent, null, 2)], { type: 'application/json' }))
    const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-')
    Object.assign(document.createElement('a'), { href: url, download: `plan-${slug(us.name)}-${slug(them.name)}.json` }).click()
    setTimeout(() => URL.revokeObjectURL(url), 60_000) // some browsers are still reading it
  }
  const open = async (file?: File) => {
    if (!file) return
    setSaid(undefined)
    try {
      const saved = await openFile(file, meta)
      if (samePlan(saved, { series, edits }, meta)) setSaid({ text: 'That’s the plan you’re looking at.' })
      else dispatch({ type: 'offer', plan: saved })
    } catch (e) {
      setSaid({ text: (e as Error).message })
    }
  }
  return (
    <div className="files">
      <button type="button" className="main" onClick={() => window.print()}>Print</button>
      <button type="button" onClick={() => void link()}>Copy a link</button>
      <button type="button" onClick={() => void copy(planText(plan, series, edits.disabled), 'Copied. Paste it into a chat.')}>Copy as text</button>
      <button type="button" onClick={save}>Save to a file</button>
      <button type="button" onClick={() => input.current?.click()}>Open a file</button>
      <input ref={input} type="file" accept="application/json" hidden onChange={(e) => { void open(e.target.files?.[0]); e.target.value = '' }} />
      <p role="status">{said?.text}</p>
      {said?.copy && <textarea aria-label="To copy" readOnly rows={3} value={said.copy} onFocus={(e) => e.target.select()} />}
    </div>
  )
}
