import { useEffect, useMemo, useReducer, useRef, useState, useSyncExternalStore } from 'react'
import { useQuery, type Meta, type Role, type Team } from './lib/api'
import { day } from './lib/format'
import { AppContext, follow, reduce, restore, store, useApp, type AppState, type BestOf } from './lib/series'
import { Draft } from './pages/Draft'
import { Follow, FollowList } from './pages/Follow'
import { League } from './pages/League'
import { Meetings } from './pages/Meetings'
import { Plan } from './pages/Plan'
import { Practice } from './pages/Practice'
import { Proof } from './pages/Proof'
import { Replay } from './pages/Replay'
import { Scout } from './pages/Scout'
import { Broken } from './parts/Broken'
import { Choice } from './parts/controls'
import { PasteDialog } from './parts/PasteDialog'
import { PlayerDialog } from './parts/PlayerDialog'
import { Strips } from './parts/Strips'
import { Tip } from './parts/Tip'

const PAGES = [['plan', 'Plan'], ['scout', 'Scout'], ['practice', 'Practice'], ['draft', 'Draft'], ['proof', 'Proof']] as const

const onRoute = (tell: () => void) => {
  window.addEventListener('hashchange', tell)
  return () => window.removeEventListener('hashchange', tell)
}

function useRoute(): string[] {
  const hash = useSyncExternalStore(onRoute, () => window.location.hash)
  return hash.replace(/^#\/?/, '').split('/').map((part) => {
    try {
      return decodeURIComponent(part)
    } catch {
      return part // a stray % is no reason to show nothing at all
    }
  })
}

export function App() {
  const { data: meta, error } = useQuery<Meta>('/api/meta')
  if (error) return <main className="surface notice"><h1>Can’t load the match data</h1><p>{error}</p></main>
  if (!meta) return <main className="surface notice" aria-busy="true"><p>Loading match data</p></main>
  return <Loaded meta={meta} />
}

function Loaded({ meta }: { meta: Meta }) {
  const [saved, dispatch] = useReducer(reduce, meta, restore)
  const [editing, setEditing] = useState<{ team: string; role: Role } | null>(null)
  const [pasting, setPasting] = useState<{ from?: { team: string; role: Role } } | null>(null)
  const [page = '', id, followed] = useRoute()
  const main = useRef<HTMLElement>(null)
  const teams = `${saved.series.us} ${saved.series.them}` // what a page remembers about these two says nothing about others
  useEffect(() => store(meta, saved), [meta, saved])
  useEffect(() => follow(meta, (saved) => dispatch({ type: 'stored', saved })), [meta])

  const app = useMemo<AppState>(() => {
    const team = (tid: string) => meta.teams.find((t) => t.id === tid)!
    return {
      meta, dispatch, ...saved, us: team(saved.series.us), them: team(saved.series.them),
      editPlayer: (tid, role) => setEditing({ team: tid, role }),
      pastePools: (from) => setPasting({ from }),
    }
  }, [meta, saved])

  const current = PAGES.find(([key]) => key === page)?.[0] ?? 'plan'
  const first = useRef(true)
  useEffect(() => {
    document.title = `${PAGES.find(([key]) => key === current)![1]}, ${app.us.name} against ${app.them.name}`
  }, [current, app])
  useEffect(() => {
    if (!first.current) {
      window.scrollTo(0, 0)
      main.current?.focus({ preventScroll: true })
    }
    first.current = false
  }, [current, id, followed])

  return (
    <AppContext value={app}>
      <header className="frame">
        <a className="brand" href="#/plan">Fearless</a>
        <Matchup />
        <nav aria-label="Pages">
          {PAGES.map(([key, label]) => <a key={key} href={`#/${key}`} aria-current={key === current ? 'page' : undefined}>{label}</a>)}
        </nav>
      </header>
      <main ref={main} className="surface" tabIndex={-1}>
        {meta.data.demo && (
          <p className="demo">
            {current === 'proof' && !id
              ? 'The results on this page are real. The teams, players and matches in the rest of this demo are made up.'
              : 'This is a demo. Every team, player and match in it is made up.'}
          </p>
        )}
        <Strips link={page === 'shared' ? (id ?? '') : undefined} />
        <Broken key={`${page} ${id}`}>
        {current === 'plan' && <Plan />}
        {current === 'scout' && (id === 'report' ? <Scout /> : <League />)}
        {current === 'practice' && <Practice />}
        {current === 'draft' && (id !== 'follow' ? <Draft key={teams} /> : followed ? <Follow key={`${followed} ${teams}`} id={followed} /> : <FollowList key={teams} />)}
        {current === 'proof' && (id === 'meetings' ? <Meetings /> : id ? <Replay key={id} id={id} /> : <Proof key={teams} />)}
        </Broken>
      </main>
      <footer className="frame">
        <p><Credit data={meta.data} /> Champion portraits: Riot Data Dragon.</p>
        <p>
          Fearless isn’t endorsed by Riot Games and doesn’t reflect the views or opinions of Riot Games or anyone officially involved in producing or
          managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.
        </p>
      </footer>
      {editing && <PlayerDialog key={editing.team + editing.role} {...editing} onClose={() => setEditing(null)} />}
      {pasting && <PasteDialog {...pasting} onClose={() => setPasting(null)} />}
      <Tip />
    </AppContext>
  )
}

/** Where the matches come from, and up to which day. Leaguepedia's license asks for the source, the license and a word on changes. */
function Credit({ data }: { data: Meta['data'] }) {
  if (data.demo) return 'Demo: the teams, players and matches are made up, and no real match data is included.'
  const games = `${data.games.toLocaleString('en-US')} pro games, ${day(data.from)} to ${day(data.to)}`
  if (data.source === 'grid') {
    return `${games}. Match data: official GRID esports data, used under the Sky’s The Limit hackathon license, read locally and never redistributed.`
  }
  return (
    <>
      {games}, from <a href="https://lol.fandom.com" target="_blank" rel="noreferrer">Leaguepedia</a>, shared
      under <a href="https://creativecommons.org/licenses/by-sa/3.0/" target="_blank" rel="noreferrer">CC BY-SA 3.0</a>. We picked out what the app needs and
      left out players’ real names.
    </>
  )
}

function Matchup() {
  const { series, dispatch } = useApp()
  const choose = (us: string, them: string) => {
    if (us === them) [us, them] = [series.them, series.us]
    dispatch({ type: 'teams', us, them })
  }
  return (
    <div className="matchup">
      <TeamSelect label="Our team" value={series.us} onChange={(id) => choose(id, series.them)} />
      <span>against</span>
      <TeamSelect label="Opponent" value={series.them} onChange={(id) => choose(series.us, id)} />
      <Choice<BestOf> label="Series length" hideLabel value={series.bestOf} options={[[1, 'Bo1'], [3, 'Bo3'], [5, 'Bo5']]} onChange={(bestOf) => dispatch({ type: 'bestOf', bestOf })} />
    </div>
  )
}

function TeamSelect({ label, value, onChange }: { label: string; value: string; onChange: (id: string) => void }) {
  const { meta } = useApp()
  // The new line-ups first, then everybody else as they last played, league by league.
  const group = (t: Team) => (t.roster ? `${t.roster.season} line-ups` : `${t.league}, as they last played`)
  const teams = [...meta.teams].sort((a, b) => Number(!a.roster) - Number(!b.roster) || group(a).localeCompare(group(b)) || a.name.localeCompare(b.name))
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {[...new Set(teams.map(group))].map((label) => (
        <optgroup key={label} label={label}>
          {teams.filter((t) => group(t) === label).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </optgroup>
      ))}
    </select>
  )
}
