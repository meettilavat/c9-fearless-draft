import { gameRange, pct, plural, roleName } from '../lib/format'
import { points, usePractice, type Exposed, type Learnable, type Learner, type PracticeData } from '../lib/practice'
import { playedGames, useApp } from '../lib/series'
import { Fresh, Stroke } from '../parts/controls'
import { Magnet } from '../parts/Magnet'

/** The plan turned around: who can they run out of champions on our side, and which new champion would help most? */
export function Practice() {
  const { series, us, them } = useApp()
  const query = usePractice()
  const over = playedGames(series) >= series.bestOf
  return (
    <>
      <div className="intro">
        <h1>What should we practice?</h1>
        <p className="lead">
          {over
            ? <>This series is over. Start the next one under <a href="#/plan">Plan</a>, and this page works out what to get ready for it.</>
            : series.bestOf === 1
              ? `Nobody runs out of champions in a single game, but picks and bans can still keep a player off what they know. We let ${them.name} go after each of our players in turn, then gave that player one new champion and played the game again.`
              : `They can run us out of champions too. We let ${them.name} go after each of our players in turn, then gave that player one new champion and played the series again.`}
        </p>
      </div>
      {!over && (
        <Fresh query={query}>
          {query.data
            ? <Loaded data={query.data} title={`${us.name}: what to practice before ${them.name}`} />
            : !query.error && <p className="empty">Playing the series again with every champion our players could add</p>}
        </Fresh>
      )}
    </>
  )
}

function Loaded({ data, title }: { data: PracticeData; title: string }) {
  const { answer, players } = data
  const first = answer && (players.find((p) => p.role === answer.role) as Exposed)
  return (
    <>
      <h1 className="paper">{title}</h1>
      {first ? <Answer data={data} who={first} normal={answer.normal} popular={answer.popular} /> : <Nothing data={data} />}
      <section className="week">
        <header>
          <h2>Player by player</h2>
          <button type="button" className="screen" onClick={() => window.print()}>Print</button>
        </header>
        <p className="hint">
          Whoever they can hurt most comes first. The bars show how often a player would be off comfort in {gameRange(data.late)} as their target with one more
          champion ready, and the black tick is where that player stands now. <span className="paper">Tick a box for every practice game.</span>
        </p>
        <ul className="learners">{players.map((p) => <Row key={p.role} data={data} player={p} />)}</ul>
        <Fine data={data} />
      </section>
    </>
  )
}

/** One champion for one player, and what it changes. */
function Answer({ data, who, normal, popular }: { data: PracticeData; who: Exposed; normal: number; popular: Learnable | null }) {
  const late = gameRange(data.late)
  const [best, ...others] = who.learn
  const [worst] = data.players
  const most = data.players.every((p) => p.known) ? `${who.player} is the player they can hurt most. ` : `Of the players whose pools we know, ${who.player} is the one they can hurt most. `
  const equals = others.filter((c) => points(c.off) - points(best.off) <= 2).map((c) => c.champion)
  return (
    <section className="answer">
      <Magnet name={best.champion} size={104} tip="" />
      <div className="call">
        <h2>Get {best.champion} ready for {who.player}</h2>
        <p className="big">
          <b>{pct(best.off)}</b> {data.late.length === 1 ? `of the time off comfort in ${late}` : `of ${late} off comfort`} if {who.player} is their target, instead
          of {pct(who.now)}.
        </p>
        <p>
          {worst.role === who.role ? most : `They can hurt ${worst.player} more, but no champion we tried changes that. `}
          {points(who.normal) > points(normal) && `If they draft normally, it’s ${pct(normal)} instead of ${pct(who.normal)}. `}
          {equals.length > 0 && `${equals.join(' and ')} would help about as much.`}
        </p>
        <Decide player={who} champion={best.champion} main />
      </div>
      <div className="why">
        <h3>Why {best.champion}</h3>
        <dl>
          <div><dt>Recent games it was picked or banned in</dt><dd>{pct(best.use)}</dd></div>
          <div><dt>How often it’s neither gone nor banned in {late}</dt><dd>{pct(best.there)}</dd></div>
          <div><dt>Stage games {who.player} has on it</dt><dd>{best.stage_games || 'None'}</dd></div>
        </dl>
        {popular && (
          <p>
            Everybody wants {popular.champion}, so learning it would help less. It was picked or banned in {pct(popular.use)} of recent games, and it’s only still
            there {share(popular.there, data.late)}.
          </p>
        )}
      </div>
    </section>
  )
}

function Nothing({ data }: { data: PracticeData }) {
  const known = data.players.some((p) => p.known)
  return (
    <section className="answer">
      <div className="call">
        <h2>{known ? 'No single champion stands out' : 'We don’t know what our players can play'}</h2>
        <p>{known ? 'None of the champions we tried changes much for anybody in this line-up.' : 'Add what they play below, and this page works out what’s missing.'}</p>
      </div>
    </section>
  )
}

function Row({ data, player: p }: { data: PracticeData; player: Learner }) {
  const { us, editPlayer } = useApp()
  const late = gameRange(data.late)
  return (
    <li>
      <div>
        <span>{roleName[p.role]}</span>
        <button type="button" className="name" onClick={() => editPlayer(us.id, p.role)} data-tip="Edit what they can play">{p.player ?? 'Nobody yet'}</button>
        <small>{p.known ? plural(p.comfort, 'comfort champion') : 'Pool unknown'}</small>
        {p.known && <p><b>{pct(p.now)}</b> off comfort in {late} as their target, {pct(p.normal)} if they draft normally</p>}
        <div aria-live="polite"><Changes player={p} /></div>
      </div>
      {p.known ? (
        <ol className="ways">
          {p.learn.map((c) => (
            <li key={c.champion}>
              <Magnet name={c.champion} size={40} tip="" />
              <span className="what"><b>{c.champion}</b><small>{about(c, data.late)}</small></span>
              <Stroke value={c.off} mark={p.now} tip={`${pct(c.off)} off comfort in ${late}\nwith ${c.champion} ready, ${points(c.drop)} points less than now`} />
              <Decide player={p} champion={c.champion} />
              <span className="paper boxes" aria-hidden="true"><i /><i /><i /></span>
            </li>
          ))}
          {p.then && (
            <li>
              <span className="what">With both {p.learn[0].champion} and {p.then.champion}</span>
              <Stroke value={p.then.off} mark={p.now} tip={`${pct(p.then.off)} off comfort in ${late}\nwith both ready`} />
            </li>
          )}
          {!p.learn.length && <li><span className="what"><small>We looked at {plural(p.tried, 'champion')}. None makes a difference we can measure.</small></span></li>}
        </ol>
      ) : (
        <p className="empty">
          {p.role_swap ? `Has never played ${p.role} on stage in the data. ` : 'Fewer than three stage games on any champion. '}
          <button type="button" className="plain" onClick={() => editPlayer(us.id, p.role)}>Add what they play</button>
        </p>
      )}
    </li>
  )
}

const share = (x: number, late: number[]) => (late.length === 1 ? `${pct(x)} of the time` : `in ${pct(x)} of ${gameRange(late)}`)
const about = (c: Learnable, late: number[]) =>
  `${c.stage_games ? `${plural(c.stage_games, 'stage game')} so far` : 'No stage games'}, still there ${share(c.there, late)}`

/** Count a champion as ready everywhere in the app, or stop suggesting it. */
function Decide({ player, champion, main }: { player: Exposed; champion: string; main?: boolean }) {
  const { dispatch } = useApp()
  const set = (level: 'ready' | 'off') => dispatch({ type: 'pool', player: player.player_id!, champion, level })
  return (
    <span className="decide">
      <button type="button" className={main ? 'main' : undefined} onClick={() => set('ready')} data-tip="Count it as ready, in the plan and the draft too"
        aria-label={`Add ${champion} to ${player.player}’s pool`}>{main ? `Add it to ${player.player}’s pool` : 'Add'}</button>
      <button type="button" className="plain" onClick={() => set('off')} aria-label={`${player.player} won’t play ${champion}`}>Won’t play it</button>
    </span>
  )
}

/** What the coach changed about this player's pool, with a way back. */
function Changes({ player: p }: { player: Learner }) {
  const { us, edits, dispatch, editPlayer } = useApp()
  const mine = Object.entries((p.player_id && edits.pools[p.player_id]) || {})
  if (!mine.length) return null
  if (mine.length > 3)
    return <small>You changed {mine.length} champions. <button type="button" className="plain" onClick={() => editPlayer(us.id, p.role)}>See them</button></small>
  return mine.map(([champion, level]) => (
    <small key={champion}>
      {level === 'off' ? `Won’t play ${champion}.` : `${champion} counts as ${level === 'main' ? 'a main pick' : 'ready'}.`}{' '}
      <button type="button" className="plain" aria-label={`Undo ${champion} for ${p.player}`}
        onClick={() => dispatch({ type: 'pool', player: p.player_id!, champion, level: null })}>Undo</button>
    </small>
  ))
}

function Fine({ data }: { data: PracticeData }) {
  const { change, players } = data.on_stage
  return (
    <p className="hint">
      Simulated: {data.runs} series for each champion, with both teams drafting the way they have on stage. A difference of a point or two between champions is
      noise. A champion you add counts like four stage games, and the other side is assumed to know about it. Real matches point the same way: for each champion
      players had added to their comfort pool, they were off comfort {Math.abs(points(change))} points less often late in a series ({players} players, each
      compared with themselves a few months earlier). None of this says who wins.
    </p>
  )
}
