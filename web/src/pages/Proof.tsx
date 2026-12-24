import { useState } from 'react'
import { useQuery, type Bin, type HitRates, type ProofData, type SeriesRow } from '../lib/api'
import type { Evidence } from '../lib/evidence'
import { day, pct, plural } from '../lib/format'
import { useApp } from '../lib/series'
import { vars } from '../lib/style'
import { Choice, Fresh, Stroke } from '../parts/controls'

/** Why a coach should, and shouldn't, believe the rest of the app. */
export function Proof() {
  const results = useQuery<ProofData>('/api/proof')
  const evidence = useQuery<Evidence>('/api/evidence')
  const [d, e] = [results.data, evidence.data]
  return (
    <>
      <h1>How often is it right?</h1>
      <Fresh query={{ data: d && e, loading: results.loading || evidence.loading, error: results.error ?? evidence.error }}>
        {d && e && (
          <>
            <p className="lead">
              We replayed {d.games} real {Object.keys(d.by_league).join(' and ')} games from {day(d.start)} to {day(d.end)}, one match day at a
              time. For each day the app only knew what had happened before it.
            </p>
            <Drain d={d} />
            <Taken e={e} />
            <Forecasts d={d} e={e} />
            <Guesses d={d} />
            <Limits d={d} e={e} />
          </>
        )}
      </Fresh>
      <RealSeries />
    </>
  )
}

function Drain({ d }: { d: ProofData }) {
  const { bins, players } = d.drain
  const label = (from: number, to: number) => (from === 0 ? `Under ${pct(to)} gone` : to >= 1 ? `Over ${pct(from)} gone` : `${pct(from)} to ${pct(to)} gone`)
  return (
    <section className="claim">
      <div>
        <h2>Draining a pool pushes players off comfort</h2>
        <p>
          With their usual champions nearly untouched, players were off comfort {pct(bins[0].adjusted)} of the time. With most of them gone it was{' '}
          {pct(bins[bins.length - 1].adjusted)}.
        </p>
        <p className="hint">
          Off comfort means on a champion they had played fewer than three times on stage. {players} players in {d.series.series} series, each
          compared with their own average, so players who simply have a small pool don’t create the effect.
        </p>
      </div>
      <figure>
        <figcaption>How often players were off comfort, by how much of their usual pool was gone</figcaption>
        <dl className="bars wide">
          {bins.map((b) => (
            <div key={b.from}>
              <dt>{label(b.from, b.to)}</dt>
              <dd><Stroke value={b.adjusted} tip={`${pct(b.adjusted)} off comfort\n${b.n.toLocaleString('en-US')} times a player drafted\n${pct(b.raw)} before comparing players with themselves`} /></dd>
            </div>
          ))}
        </dl>
      </figure>
    </section>
  )
}

function Taken({ e }: { e: Evidence }) {
  const [none, , two] = e.taken.levels
  const label = ['None taken', 'One taken', 'Two taken', 'Three or more']
  return (
    <section className="claim">
      <div>
        <h2>It’s the other team’s picks that do it</h2>
        <p>
          Players use up their own champions too, so here we only count what the other team took from them. With none taken, players were off comfort{' '}
          {pct(none.happened)} of the time. With two taken it was {pct(two.happened)}.
        </p>
        <p>The app has the size right. Knowing only which champions were gone, it said {pct(none.said)} and {pct(two.said)} for the same games.</p>
        <p className="hint">
          {e.players} players in {e.series} series since {month(e.start)}, each compared with their own average. The game number, the size of
          their pool and what their own team had used are held equal. When the player opposite took a champion they don’t play, it didn’t
          push them off comfort.
        </p>
      </div>
      <figure>
        <figcaption>How often players were off comfort, by how many of their champions the other team had taken</figcaption>
        <dl className="bars wide">
          {e.taken.levels.map((l) => (
            <div key={l.taken}>
              <dt>{label[l.taken]}</dt>
              <dd><Stroke value={l.happened} mark={l.said} tip={`${pct(l.happened)} off comfort\nThe app said ${pct(l.said)}\n${l.n.toLocaleString('en-US')} times a player drafted`} /></dd>
            </div>
          ))}
        </dl>
        <p className="hint">The black mark is what the app said.</p>
      </figure>
    </section>
  )
}

function Forecasts({ d, e }: { d: ProofData; e: Evidence }) {
  const s = d.series
  const named = e.calls.named
  return (
    <section className="claim">
      <div>
        <h2>The forecasts hold up</h2>
        <p>
          Before each of those {s.series} series we simulated it, then checked who really ended up off comfort. Of the third of players it called safest,{' '}
          {pct(s.low_third)} did. Of the third it called most exposed, {pct(s.high_third)} did.
        </p>
        <p>
          That goes for the player it tells you to go after, too. Late in a series, they were off comfort in {pct(named.off / named.of)} of games
          since {month(e.start)}. It had said {pct(named.said!)}.
        </p>
        <table className="numbers">
          <caption>Off comfort, by game</caption>
          <thead><tr><td /><th scope="col">Forecast</th><th scope="col">Real</th><th scope="col">Players checked</th></tr></thead>
          <tbody>
            {s.by_game.map((g) => <tr key={g.game}><th scope="row">Game {g.game}</th><td>{pct(g.said)}</td><td>{pct(g.happened)}</td><td>{g.n.toLocaleString('en-US')}</td></tr>)}
          </tbody>
        </table>
      </div>
      <Reliability bins={s.reliability} />
    </section>
  )
}

/** Forecast against reality: on the dashed line, 40% really means 40%. */
function Reliability({ bins }: { bins: Bin[] }) {
  const size = 400
  const pad = { left: 66, bottom: 50, top: 12, right: 16 }
  const x = (v: number) => pad.left + v * (size - pad.left - pad.right)
  const y = (v: number) => size - pad.bottom - v * (size - pad.bottom - pad.top)
  const ticks = [0, 0.25, 0.5, 0.75, 1]
  return (
    <figure className="reliability">
      <figcaption>Forecast against what happened</figcaption>
      <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label={bins.map((b) => `Forecast ${pct(b.said)}, real ${pct(b.happened)}`).join('. ')}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={x(0)} x2={x(1)} y1={y(t)} y2={y(t)} className="grid" />
            <text x={x(0) - 9} y={y(t) + 5} textAnchor="end">{pct(t)}</text>
            <text x={x(t)} y={y(0) + 20} textAnchor="middle">{pct(t)}</text>
          </g>
        ))}
        <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} className="reference" />
        <text x={x(1)} y={y(0.33)} textAnchor="end">Dashed: a perfect forecast</text>
        <text x={x(0.5)} y={size - 6} textAnchor="middle">We said they’d be off comfort</text>
        <text transform={`translate(12 ${y(0.5)}) rotate(-90)`} textAnchor="middle">They were</text>
        {bins.map((b) => (
          <g key={b.from} tabIndex={0} data-tip={`${pct(b.happened)} were off comfort\nwhen we said ${pct(b.said)}\n${b.n} players checked`}>
            <circle cx={x(b.said)} cy={y(b.happened)} r={16} className="hit" />
            <circle cx={x(b.said)} cy={y(b.happened)} r={7} className="point" />
          </g>
        ))}
      </svg>
    </figure>
  )
}

function Guesses({ d }: { d: ProofData }) {
  const { pick, ban } = d.actions
  return (
    <section>
      <h2>It sees half of all picks and bans coming</h2>
      <p className="measure">
        {pct(pick.model.top5)} of real picks and {pct(ban.model.top5)} of real bans were among its five best guesses. Always guessing the most popular
        champions gets you {pct(pick.popular.top5)} and {pct(ban.popular.top5)}.
      </p>
      <p className="keys">
        <span className="key"><i className="dot normal" />Guessing the most popular</span>
        <span className="key"><i className="dot commit" />This app</span>
      </p>
      <div className="guesses">
        <Hits title={`${pick.model.n.toLocaleString('en-US')} picks`} {...pick} />
        <Hits title={`${ban.model.n.toLocaleString('en-US')} bans`} {...ban} />
      </div>
    </section>
  )
}

function Hits({ title, model, popular }: { title: string; model: HitRates; popular: HitRates }) {
  return (
    <div>
      <h3>{title}</h3>
      {([['top1', 'First guess'], ['top3', 'In the top 3'], ['top5', 'In the top 5'], ['top10', 'In the top 10']] as const).map(([k, label]) => (
        <div key={k} className="hit-row">
          <span>{label}</span>
          <span className="track" style={vars({ a: popular[k], c: model[k] })}>
            <i className="span" />
            <i className="dot normal" data-tip={`${pct(popular[k])}\nguessing the most popular`} />
            <i className="dot commit" data-tip={`${pct(model[k])}\nthis app`} />
            <span className="from">{pct(popular[k])}</span>
            <span className="to">{pct(model[k])}</span>
          </span>
        </div>
      ))}
    </div>
  )
}

function Limits({ d, e }: { d: ProofData; e: Evidence }) {
  const w = d.winners
  const lane = e.gold_in_lane.minute_15
  const jungle = e.map_habits.jungle_2026
  return (
    <section>
      <h2>What it can’t do</h2>
      <ul className="limits">
        <li><b>Tell you who wins.</b> From team strength alone we call {pct(w.strength.accuracy)} of {w.games} games right. Adding everything about the draft makes it {pct(w.strength_and_draft.accuracy)}. Teams with more of their champions left didn’t clearly win more.</li>
        <li><b>Promise that off comfort means beaten.</b> It cost players nothing in lane: after 15 minutes the difference was {Math.abs(lane.gold)} gold, where a typical gap is {lane.typical_gap}. They won less this season, but over both seasons that could be luck.</li>
        <li><b>Prove a plan before you try it.</b> What losing champions does to a player is measured. How many you can take by going after one is simulated, because nobody does it on purpose yet: the player hit hardest loses {e.focus.happened.toFixed(1)} a series, and drafts that aim at nobody give {e.focus.normal.toFixed(1)}.</li>
        <li><b>Tell you where their jungler will be.</b> Junglers differ by about {Math.round(jungle.spread_players * 100)} points in how much of the early game they spend on the top half of the map. From one game to the next it’s {Math.round(jungle.spread_games * 100)}, so a habit is hard to see.</li>
        <li><b>See scrims, solo queue or signings.</b> It only knows stage games until you add what you know to a player’s pool.</li>
        <li><b>Predict a surprise.</b> It follows habits, so a champion a team has saved all week will catch it out too.</li>
        <li><b>Mark its own homework perfectly.</b> We compared several versions of the model on these same games, so small differences here mean little.</li>
      </ul>
    </section>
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

const month = (iso: string) => new Date(iso + 'T12:00:00').toLocaleDateString('en-US', { month: 'long', year: 'numeric' })
