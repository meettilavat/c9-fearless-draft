/** Champion portraits from Riot's public Data Dragon CDN. Without a connection the app shows initials instead. */
import { useMemo, useSyncExternalStore } from 'react'

const CDN = 'https://ddragon.leagueoflegends.com'
const norm = (name: string) => name.toLowerCase().replace(/[^a-z]/g, '')
const ALIASES: Record<string, string> = { wukong: 'monkeyking', nunuwillump: 'nunu', renataglasc: 'renata' }

let urls: ReadonlyMap<string, string> = new Map()
let names: readonly string[] = []
const listeners = new Set<() => void>()

async function load() {
  const [version] = await fetch(`${CDN}/api/versions.json`).then((r) => r.json())
  const { data } = await fetch(`${CDN}/cdn/${version}/data/en_US/champion.json`).then((r) => r.json())
  const found = new Map<string, string>()
  for (const c of Object.values<{ id: string; name: string }>(data)) {
    const url = `${CDN}/cdn/${version}/img/champion/${c.id}.png`
    found.set(norm(c.name), url).set(norm(c.id), url)
  }
  urls = found
  names = Object.values<{ name: string }>(data).map((c) => c.name)
  listeners.forEach((tell) => tell())
}
load().catch(() => {})

const listen = (tell: () => void) => {
  listeners.add(tell)
  return () => listeners.delete(tell)
}
const same = (name: string) => ALIASES[norm(name)] ?? norm(name)

/** Champions that exist in the game but have never been seen in the match data, so they can still be entered. */
export function useNewChampions(known: { name: string }[]): { name: string }[] {
  const all = useSyncExternalStore(listen, () => names)
  return useMemo(() => {
    const seen = new Set(known.map((c) => same(c.name)))
    return all.filter((name) => !seen.has(same(name))).map((name) => ({ name }))
  }, [all, known])
}

export function usePortrait(name: string): string | undefined {
  const all = useSyncExternalStore(listen, () => urls)
  const key = norm(name)
  return all.get(ALIASES[key] ?? key) ?? all.get(key)
}
