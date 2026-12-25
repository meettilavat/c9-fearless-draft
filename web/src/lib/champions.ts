/** Every champion a coach can talk about, also those the match data has never seen: new ones, and ones no team plays. */
import { useMemo } from 'react'
import type { ByRole } from './api'
import { rolesOf } from './pools'
import { useNewChampions } from './portraits'
import { lineupOf, useApp } from './series'

export interface AnyChampion {
  name: string
  roles?: ByRole<number> // missing: nobody has brought it to stage and no player has it, so the plan can't use it
}

/** By name. A champion nobody has brought to stage plays the roles of the players who have it now. */
export function useChampions(): AnyChampion[] {
  const { meta, edits, us, them } = useApp()
  const newer = useNewChampions(meta.champions)
  return useMemo(() => {
    const roles = rolesOf(edits.pools, [us, them].map((team) => lineupOf(meta, edits, team)))
    const seen = new Set(meta.champions.map((c) => c.name))
    const unseen = [...new Set([...newer.map((c) => c.name), ...Object.keys(roles)])].filter((name) => !seen.has(name))
    return [...meta.champions, ...unseen.map((name) => ({ name, roles: roles[name] }))].sort((a, b) => a.name.localeCompare(b.name))
  }, [meta, edits, us, them, newer])
}

/** Why the plan leaves a champion out, or '' when it doesn't. */
export function useLeftOut(): (champion: string) => string {
  const { edits } = useApp(), champions = useChampions()
  return (champion) => {
    if (edits.disabled?.includes(champion)) return 'Disabled, so the plan leaves it out'
    return champions.some((c) => c.name === champion && c.roles) ? '' : 'No player has it now, so the plan leaves it out'
  }
}
