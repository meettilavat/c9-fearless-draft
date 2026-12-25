import { useState } from 'react'
import { useQuery, type Kind, type SeriesRow } from '../lib/api'
import type { Calls, Counted, Evidence, Level, Measured, Results } from '../lib/evidence'
import { day, pct, plural } from '../lib/format'
import { useApp } from '../lib/series'
import { vars } from '../lib/style'
import { Choice, Fresh, Stroke } from '../parts/controls'

/** Why a coach should, and shouldn't, believe the rest of the app. The results ship with it, so they are the same whichever
 *  matches it runs on. Only the series at the end come from those. */
export function Proof() {
  const results = useQuery<Results>('/api/proof')
  const evidence = useQuery<Evidence>('/api/evidence')
  const [d, e] = [results.data, evidence.data]
  return (
    <>
      <h1>Players do run out of champions, and we checked it twice</h1>
      <Fresh query={{ data: d && e, loading: results.loading || evidence.loading, error: results.error ?? evidence.error }}>
        {d && e && (
          <>
            <Twice e={e} />
            <Named d={d} e={e} />
            <Guesses d={d} />
            <Limits d={d} e={e} />
            <Closer e={e} />
          </>
        )}
      </Fresh>
      <RealSeries />
    </>
  )
}

const count = (n: number) => n.toLocaleString('en-US')
const LEVELS = ['None taken', 'One taken', 'Two taken', 'Three or more']

/** The answer in one picture: the same steps in the matches the app came from and in ones they didn't include. */
function Twice({ e }: { e: Evidence }) {
  const again = e.public
  const [first, second] = [e, again].map((x) => x.counted.find((c) => c.from === 9)!.levels.map(share))
  return (
    <>
      <p className="lead">
        Once a champion is played, it’s gone for the rest of the series. When the other team takes the ones a player knows, that player ends up off
        comfort: on a champion they’ve played fewer than three times on stage, or that hardly anybody plays in their role. We saw it in {e.series} series. Then we looked
        at {count(again.series)} others, from leagues, seasons and events the first ones don’t have. It was there too, though weaker.
      </p>
      <figure className="twice">
        <figcaption>How often the average player was off comfort, by how many of their champions the other team had taken</figcaption>
        <div className="pair">
          <Steps title="Where we saw it" about="The Americas, Europe and Korea. Official GRID match data." levels={e.taken.levels} />
          <Steps title="Where we checked it" about="China, the Pacific, international events, and newer seasons elsewhere. Public record on Leaguepedia." levels={again.taken.levels} />
        </div>
      </figure>
      <p className="hint">
        The black mark is what the app said for the same games. It expected less in the second set, because players there know more
        champions to fall back on: {Math.round(again.pool)} on average instead of {Math.round(e.pool)}.
      </p>
      <p className="hint">
        The bars compare players with themselves, with the number of champions they know and the game number held equal. A plain count over everybody
        doesn’t show it ({pct(everybody(e.counted, 0))} with none taken and {pct(everybody(e.counted, 2))} with two in the first set, {pct(everybody(again.counted, 0))} and {pct(everybody(again.counted, 2))} in
        the second), because players who know many champions lose more of them and cope better. Among
        players who knew nine or ten champions, it does. They were off comfort {pct(first[0])} of the time with none of those taken, and {pct(first[2])} with two taken.
        In the second set it was {pct(second[0])} and {pct(second[2])}.
      </p>
    </>
  )
}

function Steps({ title, about, levels }: { title: string; about: string; levels: Level[] }) {
  return (
    <div>
      <h2>{title}</h2>
      <p>{about}</p>
      <dl className="bars wide">
        {levels.map((l) => (
          <div key={l.taken}>
            <dt>{LEVELS[l.taken]}</dt>
            <dd><Measure happened={l.happened} said={l.said} n={`From ${count(l.n)} drafts of a player`} /></dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

/** What happened as a stroke, what the app had said as a mark on it. */
function Measure({ happened, said, n }: { happened: number; said: number; n: string }) {
  return (
    <Stroke value={happened} mark={said} tip={`${pct(happened)} off comfort\nThe app said ${pct(said)}\n${n}`}>
      {pct(happened)}<span className="sr"> off comfort, the app said {pct(said)}</span>
    </Stroke>
  )
}

/** Picking one player out of five could flatter the forecast, so the plan's own choice is checked by itself. */
function Named({ d, e }: { d: Results; e: Evidence }) {
  const { calls, worlds } = e.public
  const row = (c: Calls, what: string) => (
    <div>
      <dt>{what}<small>{count(c.plans)} plans</small></dt>
      <dd><Measure happened={c.named.off / c.named.of} said={c.named.said!} n={plural(c.named.of, 'late game')} /></dd>
    </div>
  )
  const expected = (c: Calls) => [c.named, c.others].reduce((sum, x) => sum + x.said! * x.of, 0)
  return (
    <section className="claim">
      <div>
        <h2>The player it tells you to go after is off comfort about as often as it says</h2>
        <p>For every best of 3 and 5 in these sets we made the plan again, for both teams, from what was known that morning.</p>
        <p>
          Worlds 2026, the world championship, is the strictest of these tests: the app was made from matches that ended before it began. There it
          expected too much. The players it named were off comfort in {worlds.named.off} of {worlds.named.of} late games, and it had
          expected {Math.round(worlds.named.said! * worlds.named.of)}, give or take {Math.round(1.96 * worlds.error * worlds.named.of)}. Over all
          players it was {worlds.named.off + worlds.others.off}, and it had expected {Math.round(expected(worlds))}. At Worlds they stuck to what they
          knew more than it thought.
        </p>
        <p>
          It knows who is safe, too. Of the third of players it called safest in 2026, {pct(d.public.series.low_third)} ended up off comfort. Of the
          third it called most exposed, {pct(d.public.series.high_third)} did.
        </p>
      </div>
      <figure>
        <figcaption>How often the player it named was off comfort late in a series</figcaption>
        <dl className="bars wide">
          {row(e.calls, 'Where we saw it')}
          {row(calls, 'Where we checked it')}
          {row(worlds, 'Worlds 2026 alone')}
        </dl>
        <p className="hint">The black mark is what the app said. Late is games 2 and 3 in a best of 3, games 3 to 5 in a best of 5.</p>
      </figure>
    </section>
  )
}

function Guesses({ d }: { d: Results }) {
  return (
    <section>
      <h2>It sees more than half of all picks and bans coming</h2>
      <p className="measure">
        Before every turn in a draft the app makes a list of guesses. More than half the time, the champion they really picked or banned is among its
        top five. Naming the most popular champions for the roles that are still open does worse.
      </p>
      <p className="keys">
        <span className="key"><i className="dot normal" />Most popular for the open roles</span>
        <span className="key"><i className="dot commit" />This app</span>
      </p>
      <div className="pair">
        <Hits title={`${count(d.games)} games of the LCS and LEC in 2026, from GRID`} d={d} />
        <Hits title={`${count(d.public.games)} games worldwide in 2026, from Leaguepedia`} d={d.public} />
      </div>
    </section>
  )
}

function Hits({ title, d: { actions } }: { title: string; d: Pick<Results, 'actions'> }) {
  return (
    <div>
      <h3>{title}</h3>
      {(['pick', 'ban'] as Kind[]).map((kind) => {
        const { model, popular_open: popular } = actions[kind]
        return (
          <div key={kind} className="hit-row">
            <span>{kind === 'pick' ? 'Picks' : 'Bans'}</span>
            <span className="track" style={vars({ a: popular.top5, c: model.top5 })}>
              <i className="span" />
              <i className="dot normal" data-tip={`${pct(popular.top5)}\nnaming the most popular for the open roles`} />
              <i className="dot commit" data-tip={`${pct(model.top5)}\nthis app, ${pct(model.top1)} with its first guess`} />
              <span className="from">{pct(popular.top5)}</span>
              <span className="to">{pct(model.top5)}</span>
            </span>
          </div>
        )
      })}
    </div>
  )
}

function Limits({ d, e }: { d: Results; e: Evidence }) {
  const { strength, strength_and_draft: draft } = d.winners
  const lane = e.gold_in_lane.minute_15
  return (
    <section>
      <h2>What it can’t do</h2>
      <ul className="limits">
        <li><b>Tell you who wins.</b> From team strength alone we call {(100 * strength.accuracy).toFixed(1)}% of games right. Adding what we know about the draft makes it {(100 * draft.accuracy).toFixed(1)}%.</li>
        <li><b>Promise that off comfort means beaten.</b> Weaker teams have more players off comfort, and they lose more. But from one game to the next in the same series, it made no clear difference to who won. It didn’t cost players gold either: {Math.abs(lane.gold)} after 15 minutes, where a typical gap is {lane.typical_gap}.</li>
        <li><b>Prove a plan before you try it.</b> What losing champions does to a player is measured. How many you can take by going after one is simulated, because we see no sign that anybody does it on purpose yet: the player hit hardest loses {e.focus.happened.toFixed(2)} a series, and drafts that aim at nobody give {e.focus.normal.toFixed(2)}.</li>
        <li><b>Tell you where their jungler will be.</b> We looked for habits on the map. A jungler changes far more from one game to the next than junglers differ from each other.</li>
        <li><b>See what isn’t on stage.</b> Practice games, solo queue and signings outside the LCS are missing until you add what you know to a player’s pool. A champion a team has saved all week will catch it out too.</li>
        <li><b>Mark its own homework perfectly.</b> We compared about 220 versions of the model on the same games, so small differences here mean little.</li>
      </ul>
    </section>
  )
}

const PARTS = [
  ['usual', 'We draft as usual'], ['bans', 'Only the plan’s bans, one in each of these games'], ['picks', 'Only its picks, one in every game'], ['lean', 'The whole plan'],
  ['random', 'The whole plan, but its champions in random order'], ['reversed', 'The whole plan, but from the other end of its list'], ['commit', 'All in: its picks, and three bans in each of these games'],
] as const

/** For people who want to dig. Each line says what it found, so it can stay closed. */
function Closer({ e }: { e: Evidence }) {
  const plan = e.public.plan['5']
  return (
    <section className="closer">
      <h2>A closer look</h2>
      <details>
        <summary>It showed up in every region</summary>
        <table className="numbers">
          <caption>How often the average player was off comfort</caption>
          <thead><tr><td /><th scope="col">None of their champions taken</th><th scope="col">Two or more taken</th><th scope="col">Series</th></tr></thead>
          <Regions title="Where we saw it" of={e} />
          <Regions title="Where we checked it" of={e.public} />
        </table>
      </details>
      <details>
        <summary>You can count it, too</summary>
        <p>
          Players who know many champions lose more of them, and cope better, so a count over everybody mixes two things up. These rows compare players
          who know about equally many.
        </p>
        <table className="numbers">
          <caption>How often they were off comfort, counted</caption>
          <thead><tr><th scope="col">Champions they know</th>{LEVELS.map((l) => <th key={l} scope="col">{l}</th>)}</tr></thead>
          <Counts title="Where we saw it" of={e.counted} />
          <Counts title="Where we checked it" of={e.public.counted} />
        </table>
        <p>Part of the rise comes from later games, when a player’s own team has used some of their champions as well. The bars at the top leave that part out.</p>
      </details>
      <details>
        <summary>It’s because the champions are gone, and because the other team took them</summary>
        <ul>
          <li>Players use up their own champions too. Only the other team’s picks count here, and what a player’s own team had used is held equal.</li>
          <li>In every game the other team takes champions of a player’s role. Only the ones that player knows pushed them off comfort.</li>
          <li>The other team had taken some of their champions in its last series too, against somebody else. Those didn’t push them off comfort. So it isn’t about what the other team likes to play.</li>
        </ul>
      </details>
      <details>
        <summary>A plan works because it picks one champion a game, in the right order</summary>
        <p>
          Nobody has played by one of these plans yet, so this comes from simulated series: a best of 5 between {plan.matchups} pairs of teams, drawn at
          random, going after the two players where a plan does the most.
        </p>
        <table className="numbers">
          <caption>How often the player we go after is off comfort in games 3 to 5</caption>
          <tbody>
            {PARTS.map(([key, name]) => <tr key={key}><th scope="row">{name}</th><td>{pct(plan[key].target)}</td></tr>)}
          </tbody>
        </table>
      </details>
      <details>
        <summary>The two records agree, and we chose what counts before we saw a result</summary>
        <ul>
          <li>The first record is GRID’s official match data. Its license doesn’t let us pass it on, so only totals are here. The second is <a href="https://lol.fandom.com">Leaguepedia</a>, where fans record professional matches.</li>
          <li>All 1,697 games that are in both have the same sides, winner and roles. Of 1,680 complete drafts, 1,666 are the same in all 20 steps.</li>
          <li>From the second record we count every series the first one doesn’t have, if club teams played it on a stage and a picked champion was gone for the rest of it. That leaves out the Demacia Cup, where all champions came back for the deciding game, the national teams of the Esports Nations Cup, and the online qualifiers for the Esports World Cup. Counting the Demacia Cup and the qualifiers too gives the same answer.</li>
          <li>We worked out our totals from Leaguepedia’s match tables, which are shared under <a href="https://creativecommons.org/licenses/by-sa/3.0/">CC BY-SA 3.0</a>.</li>
        </ul>
      </details>
    </section>
  )
}

const share = ({ off, n }: { off: number; n: number }) => off / n
const everybody = (counted: Counted[], taken: number) =>
  share(counted.map((c) => c.levels[taken]).reduce((sum, x) => ({ ...x, off: sum.off + x.off, n: sum.n + x.n })))

function Counts({ title, of }: { title: string; of: Counted[] }) {
  return (
    <tbody>
      <tr><th scope="rowgroup" colSpan={5}>{title}</th></tr>
      {of.map(({ from, to, levels }) => (
        <tr key={from}>
          <th scope="row">{to ? `${from} ${to - from > 1 ? 'to' : 'or'} ${to}` : `${from} or more`}</th>
          {levels.map((l) => <td key={l.taken}>{l.n < 20 ? <span className="sr">too few to say</span> : <>{pct(share(l))} <small>of {count(l.n)}</small></>}</td>)}
        </tr>
      ))}
    </tbody>
  )
}

const REGIONS: Record<string, string> = { Americas: 'The Americas', Pacific: 'The Pacific', International: 'International events' }

function Regions({ title, of }: { title: string; of: Measured }) {
  return (
    <tbody>
      <tr><th scope="rowgroup" colSpan={4}>{title}</th></tr>
      {Object.entries(of.regions).map(([name, { series, levels }]) => (
        <tr key={name}>
          <th scope="row">{REGIONS[name] ?? name}</th>
          <td>{pct(levels[0].happened)}</td>
          <td>{pct(levels[2].happened)}</td>
          <td>{series}</td>
        </tr>
      ))}
    </tbody>
  )
}

function RealSeries() {
  const { meta, them, us } = useApp()
  const [team, setTeam] = useState<string>(us.games ? us.id : '')
  const query = useQuery<SeriesRow[]>(`/api/series?limit=16${team && `&team=${encodeURIComponent(team)}`}`)
  const teams = [us, them].filter((t) => t.games > 0).map((t): [string, string] => [t.id, t.name])
  return (
    <section className="real">
      <header>
        <h2>{meta.data.demo ? 'Try it on a made-up series' : 'Check a real series yourself'}</h2>
        <Choice<string> label="Series of" hideLabel value={team} options={[...teams, ['', 'Everyone']]} onChange={setTeam} />
      </header>
      <p className="look-back"><a href="#/proof/meetings">What would the plan have said each time {us.name} played {them.name}?</a></p>
      <Fresh query={query}>
        <ul className="results columns">
          {query.data?.map((s) => (
            <li key={s.series_id}>
              <a href={`#/proof/${s.series_id}`}>
                <b>{s.score[0]}–{s.score[1]}</b>
                <span>{s.teams[0]} against {s.teams[1]}</span>
                <small>{day(s.date)}, {plural(s.games, 'game')}</small>
              </a>
            </li>
          ))}
        </ul>
      </Fresh>
    </section>
  )
}
