const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '')

/** Items whose name matches what was typed: names starting with it first, then words, then anywhere. */
export function search<T extends { name: string }>(items: T[], typed: string): T[] {
  const q = norm(typed)
  if (!q) return []
  const rank = (name: string) => {
    if (norm(name).startsWith(q)) return 0
    if (name.split(/[\s'.&]+/).some((w) => norm(w).startsWith(q))) return 1
    return norm(name).includes(q) ? 2 : 3
  }
  return items
    .map((item) => [rank(item.name), item] as const)
    .filter(([r]) => r < 3)
    .sort((a, b) => a[0] - b[0])
    .map(([, item]) => item)
}
