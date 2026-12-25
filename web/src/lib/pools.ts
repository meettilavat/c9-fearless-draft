/** Reads champion pools the way coaches keep them: cells from Google Sheets or Excel, comma lists, or one name per line. */
import type { ByRole, Edits, Level, Role, Who } from './api'

export interface Person { id: string; name: string; role: Role; who: Who }
export interface Known {
  champions: string[]
  unseen: string[] // in the game, but never on stage in the data
  people: Person[] // both line-ups
  others: string[] // everyone else in the data, so that Manna isn't taken for a misspelled Janna
  teams: Record<Who, string>
}
export interface Group {
  key: string
  label: string // the name as it was typed. '' when champions came without one
  player: string | null // null: only the coach knows who this is
  other: boolean // someone in the data who isn't in either line-up
  champions: { name: string; rating: string | null }[]
}
export interface Reading {
  groups: Group[]
  ratings: { key: string; shown: string; level: Level }[] // every rating in use, and what it is taken for
  guesses: [typed: string, read: string][]
  unseen: string[] // champions nobody has brought to stage, so all there is to go by is the coach's word
  lost: string[] // what made no sense
  roles: boolean // players were named by role, so the team is an assumption
}

// ---- words ---------------------------------------------------------------------------------------------

/** Lower case letters and digits only: "Kai'Sa", "kai sa" and "KAISA" are the same. */
const norm = (s: string) => s.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]/g, '')
const table = <T extends string>(rows: Partial<Record<T, string>>) =>
  new Map(Object.entries<string | undefined>(rows).flatMap(([to, words]) => words!.split(' ').map((w) => [w, to as T] as const)))

export const SHORT = table({
  aatrox: 'aat', alistar: 'ali', aurelionsol: 'asol', blitzcrank: 'blitz', caitlyn: 'cait', cassiopeia: 'cass cassio', chogath: 'cho', drmundo: 'mundo',
  evelynn: 'eve', ezreal: 'ez', fiddlesticks: 'fiddle', gangplank: 'gp', hecarim: 'hec heca', heimerdinger: 'heimer', jarvaniv: 'j4 jarvan jarvan4',
  kaisa: 'kai', kassadin: 'kass', katarina: 'kat kata', khazix: 'k6 kha', kogmaw: 'kog', ksante: 'ks', leblanc: 'lb', leesin: 'lee', leona: 'leo',
  lissandra: 'liss', lucian: 'luc', malphite: 'malph', malzahar: 'malz', maokai: 'mao', masteryi: 'yi', missfortune: 'mf', mordekaiser: 'morde',
  morgana: 'morg', nautilus: 'naut', nidalee: 'nid', nocturne: 'noc', nunuwillump: 'nunu willump nunuandwillump', orianna: 'ori', pantheon: 'panth',
  reksai: 'rek', renataglasc: 'renata', renekton: 'renek', sejuani: 'sej', seraphine: 'sera', shyvana: 'shyv', soraka: 'raka', tahmkench: 'tahm tk',
  tristana: 'trist', tryndamere: 'trynd', twistedfate: 'tf', velkoz: 'vel', viktor: 'victor vik', vladimir: 'vlad', volibear: 'voli', warwick: 'ww',
  wukong: 'monkeyking wu wuk', xinzhao: 'xin xz', yasuo: 'yas',
})
const ROLE = table<Role>({
  top: 'top toplane toplaner', jungle: 'jungle jungler jg jgl jng jung', mid: 'mid midlane midlaner middle',
  bot: 'bot botlane botlaner bottom ad adc adcarry marksman', support: 'support sup supp',
})
const LEVEL = table<Level>({
  main: 'main mains core signature best primary s ss stier tiers t1 tier1 5',
  ready: 'ready ok okay yes y x true good solid comfort comfortable playable canplay plays secondary backup pocket situational a b atier btier tiera tierb t2 t3 tier2 tier3 4 3',
  off: 'no n never off wontplay willnotplay doesntplay doesnotplay cantplay cannotplay notplaying notready avoid bad weak learning practice practicing wip c d e f ctier dtier tierc tierd t4 t5 tier4 tier5 2 1 0',
})
const MARKS: Record<string, string> = { '✓': 'x', '✔': 'x', '☑': 'x', '✅': 'x', '✗': 'no', '✘': 'no', '✖': 'no', '❌': 'no' }
/** Headings that say nothing about a pool. */
const PLAIN = new Set('player players name names ign summoner champion champions champ champs pool pools championpool champpool pick picks rating ratings tier tiers role roles mainrole position pos lane level priority prio status type stage scrim scrims'.split(' '))
/** Headings of columns that are about something else. Everything below them is left out. */
const ASIDE = new Set('note notes comment comments remarks games gp played wins losses wr winrate kda patch date updated number rank'.split(' '))
const EMPTY = new Set('and false na none tbd'.split(' '))

type Found =
  | { is: 'champion'; name: string; typed?: string; typo?: boolean; player?: true } // typed: a guess, cut short ("Fio") or with a typo. player: a player's name too
  | { is: 'player'; person: Person; typed?: string; also?: Guess } // also: could be a champion ("Fiddle")
  | { is: 'role'; role: Role; text: string }
  | { is: 'team'; who: Who }
  | { is: 'rating'; key: string; shown: string; leads?: true } // leads: stands before its champions, "Main: Jayce, Gnar"
  | { is: 'text'; text: string; also?: Guess }
interface Guess { name: string; typed?: string; typo?: boolean }
type Token = Found & { col: number }
type Of<K extends Found['is']> = Extract<Token, { is: K }>
type Name = Of<'player' | 'role' | 'text'>
type Rating = Of<'rating'>
const is = <K extends Found['is']>(...kinds: K[]) => (t: Token): t is Of<K> => (kinds as string[]).includes(t.is)
const isChampion = is('champion'), isRating = is('rating'), isName = is('player', 'role', 'text')
const isGuess = (f: Found) => 'typed' in f && !!f.typed

/** Whether `most` edits or fewer turn one word into the other. Two swapped letters count once. */
function near(a: string, b: string, most: number): boolean {
  if (Math.abs(a.length - b.length) > most) return false
  while (a && a[0] === b[0]) [a, b] = [a.slice(1), b.slice(1)]
  if (!a || !b) return a.length + b.length <= most
  if (!most) return false
  return near(a.slice(1), b.slice(1), most - 1) || near(a.slice(1), b, most - 1) || near(a, b.slice(1), most - 1)
    || (a[0] === b[1] && a[1] === b[0] && near(a.slice(2), b.slice(2), most - 1))
}

/** The one name within `most` typos of `n`, or nothing when there are several. */
function closest(n: string, names: string[], most: number): string | undefined {
  const found = most ? names.filter((name) => near(n, name, most)) : []
  return found.length === 1 ? found[0] : undefined
}

const namesOf = (names: string[]) => new Set(names.map(norm))

type Look = (text: string) => Found | 'skip' | null

/** Returns a function that says what a piece of text is: 'skip' for nothing of interest, null when it isn't clear. */
function vocabulary({ champions, unseen, people, others, teams }: Known, numbers: boolean): Look {
  const byName = new Map([...unseen, ...champions].map((c) => [norm(c), c])), keys = [...byName.keys()]
  const starts = [...byName].flatMap(([key, name]) => [key, ...name.split(/[\s.&]+/).slice(1).map(norm)].filter(Boolean).map((word) => [word, name] as const))
  const players = new Map(people.flatMap((p) => [norm(p.name.split(' ').at(-1)!), norm(p.name)].map((n) => [n, p] as const)))
  const strangers = namesOf(others), playerKeys = [...players.keys()]
  const sides = new Map<string, Who>([...'us our ours'.split(' ').map((w) => [w, 'us'] as const), ...'them their theirs enemy opponent'.split(' ').map((w) => [w, 'them'] as const)])
  for (const who of ['us', 'them'] as const) {
    const words = teams[who].split(' '), short = words.slice(0, 2).map((w) => w[0]).join('')
    const names = [teams[who], ...words.filter((w) => !/^(team|gaming|esports)$/i.test(w)), short, words[0].replace(/^cloud9$/i, 'C9')].map(norm)
    for (const n of names) if (n.length > 1 && !SHORT.has(n)) sides.set(n, who)
  }

  const sure = (n: string) => byName.get(SHORT.get(n) ?? n)
  const champion = (n: string, typed: string): Guess | undefined => {
    if (sure(n)) return { name: sure(n)! }
    const begin = n.length < 3 ? [] : [...new Set(starts.filter(([word]) => word.startsWith(n)).map(([, name]) => name))]
    if (begin.length) return begin.length === 1 ? { name: begin[0], typed } : undefined
    const name = byName.get(closest(n, keys, n.length < 4 ? 0 : n.length < 8 ? 1 : 2) ?? '')
    return name ? { name, typed, typo: true } : undefined
  }

  const look: Look = (raw) => {
    if (Object.hasOwn(MARKS, raw)) return { is: 'rating', key: MARKS[raw], shown: raw }
    const n = norm(raw)
    if (!n) return /[\p{L}\p{N}]/u.test(raw) ? null : 'skip' // only punctuation, or another alphabet
    const tagged = /^[A-Z0-9]{2,5} (\S+)$/.exec(raw)?.[1] // "CF Acorn"
    const player = players.get(n) ?? (/['’]s$/i.test(raw) ? players.get(n.slice(0, -1)) : undefined) ?? (tagged && players.get(norm(tagged)))
    if (player) return { is: 'player', person: player, also: champion(n, raw) }
    if (ROLE.has(n)) return { is: 'role', role: ROLE.get(n)!, text: raw }
    if (sides.has(n)) return { is: 'team', who: sides.get(n)! }
    const number = /^(\d+(?:[.,]\d+)?)(?:\s*\/\s*5)?$/.exec(raw)?.[1]
    if (/^#\d+$/.test(raw)) return 'skip'
    if (number) return numbers ? { is: 'rating', key: String(Math.round(+number.replace(',', '.'))), shown: raw } : 'skip'
    if (/^\d[\d\s.,:/%()+–-]*((games?|wins?|loss(es)?|gp|wr|kda|[wlg])[\d\s.,:/%()+–-]*)*$/i.test(raw)) return 'skip' // "12-4", "56% WR"
    if (LEVEL.has(n)) return { is: 'rating', key: n, shown: raw }
    if (sure(n)) return { is: 'champion', name: sure(n)! }
    if (PLAIN.has(n) || ASIDE.has(n) || EMPTY.has(n)) return 'skip'
    if (strangers.has(n)) return { is: 'text', text: raw, also: champion(n, raw) }
    const counted = /^(\D*\p{L})\s*#?\d{1,2}$/u.exec(raw)?.[1] // "Champion 1", "Main 2": the number only counts
    if (counted && (PLAIN.has(norm(counted)) || LEVEL.has(norm(counted)))) return look(counted)
    const meant = n.length < 4 ? undefined : players.get(closest(n, playerKeys, 1) ?? '')
    if (meant) return { is: 'player', person: meant, typed: raw, also: champion(n, raw) }
    const maybe = champion(n, raw)
    return maybe ? { is: 'champion', ...maybe } : null
  }
  const seen = new Map<string, ReturnType<Look>>()
  return (text) => {
    const raw = text.replace(/\uFE0F/g, '').trim()
    if (!seen.has(raw)) seen.set(raw, look(raw))
    return seen.get(raw)!
  }
}

const BULLET = /^\s*(?:[-*•·–—>]|\d{1,2}[.)])\s+/ // "- Jayce", "1. Jayce"

/** Everything in one cell, in order. A cell can hold one name, a list, or a name with its champions. */
function tokens(cell: string, look: Look): Found[] {
  const read = (text: string): Found[] => {
    const plain = text.replace(BULLET, '').replace(/^[\s*_~`#]+(?=\D)|[\s*_~`]+$/g, '') // and "**Acorn**"
    const whole = look(plain)
    if (whole === 'skip') return []
    if (whole && !isGuess(whole)) return [whole]
    const parts = plain.split(/[\n;|•·]/).filter((s) => s.trim())
    if (parts.length > 1) return parts.flatMap(read)
    const pair = /^(.+?) ?(?:[:=→]| [-–—>] ) ?(.*)$/s.exec(plain)
    if (pair) {
      const head = read(pair[1]), rest = read(pair[2]), [first] = head
      if (head.length > 1) return [...head, ...rest]
      if (first?.is === 'rating') return [{ ...first, leads: true }, ...rest]
      return [...(rest.some((t) => t.is === 'champion') ? head.map(asName) : head), ...rest]
    }
    const items = plain.split(/[,/]/).filter((s) => s.trim())
    if (items.length > 1) return items.flatMap(read)
    return words(plain) ?? [whole ?? { is: 'text', text: plain }]
  }
  /** "Acorn Lee Sin main": only when every word makes sense, and nothing has to be guessed. */
  const words = (text: string): Found[] | null => {
    const bits = text.split(/[\s()[\]{}<>*_]+/).filter(Boolean), out: Found[] = []
    for (let i = 0; i < bits.length; ) {
      let n = Math.min(4, bits.length - i), hit: ReturnType<Look> = null
      for (; n; n--) {
        hit = look(bits.slice(i, i + n).join(' '))
        if (hit && (hit === 'skip' || !isGuess(hit))) break
        hit = null
      }
      if (!hit) return null
      if (hit !== 'skip') out.push(hit)
      i += n
    }
    return out
  }
  const tidy = cell.replace(/[^\S\n]+/g, ' ').replace(/ ?\n[\n ]*/g, '\n')
  // "Jayce (S)" keeps its rating, "Jayce (needs work)" loses the remark
  return read(tidy.replace(/ ?[([]([^()[\]]*)[)\]]/g, (_, note: string) => (look(note) && look(note) !== 'skip' ? ` : ${note} ` : ' ')))
}

// ---- cells ---------------------------------------------------------------------------------------------

/** Splits text into rows of cells. A quoted cell can hold line breaks, which is how spreadsheets copy them. */
function split(text: string, mark: string, quotes = true): string[][] {
  const rows: string[][] = [[]]
  let cell = '', quoted = false
  const end = () => {
    rows[rows.length - 1].push(cell.trim())
    cell = ''
  }
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    if (quoted) {
      if (ch !== '"') cell += ch
      else if (text[i + 1] === '"') cell += text[++i]
      else quoted = false
    } else if (ch === '"' && quotes && !cell.trim()) quoted = true
    else if (ch === mark) end()
    else if (ch === '\n') {
      end()
      rows.push([])
    } else cell += ch
  }
  end()
  return quoted ? split(text, mark, false) : rows // a quote nobody closed was just a quote
}

function grid(text: string): string[][] {
  const clean = text.normalize('NFKC').replace(/\r\n?/g, '\n').replace(/[，、]/g, ',')
  const wide = clean.includes('\t') ? clean : clean.replace(/(\S) {2,}(?=\S)/g, '$1\t') // columns lined up with spaces
  const lines = wide.split('\n')
  const uses = (mark: string) => lines.filter((l) => l.includes(mark)).length
  const rows = split(wide, ['\t', ';', ',', '|'].reduce((best, m) => (uses(m) > uses(best) ? m : best)))
  let aside = new Set<number>()
  return rows.map((row) => {
    const heads = row.map(norm)
    if (heads.filter((h) => PLAIN.has(h) || ASIDE.has(h)).length > 1) aside = new Set(heads.flatMap((h, i) => (ASIDE.has(h) || (h === 'no' && !i) ? [i] : []))) // "No.", not "no"
    return row.map((cell, i) => (aside.has(i) ? '' : cell))
  })
}

const MOST = { columns: 400, cell: 4000 } // twice as many columns as there are champions. More is no table, and would take forever

const number = (t: Token | undefined) => (t?.is === 'rating' && /^\d+$/.test(t.key) ? +t.key : null)

/** The table as tokens. Numbers from 1 to 5 can be ratings, but not when they only count, or when some are higher. */
function rowsOf(text: string, known: Known, owned: boolean): Token[][] {
  const cells = grid(text).map((row) => row.slice(0, MOST.columns).map((cell) => cell.slice(0, MOST.cell)))
  const listed = (i: number) => BULLET.test(cells[i]?.find(Boolean) ?? '')
  const read = (numbers: boolean) => {
    const look = vocabulary(known, numbers)
    const rows = cells.map((row) => row.flatMap((cell, col) => tokens(cell, look).map((t): Token => ({ ...t, col }))).slice(0, MOST.columns))
    // alone on a line with a list below it, "Sonar" is a name and not a misspelled Sona
    const opens = rows.map((row, i) => row.length === 1 && !!rows[i + 1]?.length && (!rows[i - 1]?.length || (listed(i + 1) && !listed(i))))
    const named = !owned || rows.some((row, i) => opens[i] && isName(row[0]))
    // "Sonar | Acorn" or "Acorn | Sonar", with their champions below
    const heads = ([first, ...more]: Token[], next: Token[] = []) => more.length > 0 && [first, ...more].every((t) => isName(t) || 'typo' in t) && !next.some(isName)
      && next.some((t) => isChampion(t) && ('typo' in first || t.col === first.col))
    return rows.map((row, i) => {
      if (row.length && heads(row, rows[i + 1])) return row.map(asName)
      if (row.length !== 1 || row[0].is === 'player') return row
      if (opens[i]) return named || listed(i + 1) ? row.map((t) => ('typo' in t ? asName(t) : t)) : row
      return row.map((t) => (t.is === 'text' && !t.also?.typo ? asChampion(t) : t)) // "Twist" in a list is Twisted Fate, whoever else has that name
    }).filter((row) => row.length)
  }
  const rows = read(true)
  if (rows.some((row) => row.some((t) => number(t)! > 5))) return read(false) // games played
  const counts = new Map<number, number[]>()
  const before = (row: Token[], i: number) => number(row[i]) !== null && ['champion', 'player', 'text', 'role'].includes(row[i + 1]?.is) && row[i - 1]?.is !== 'champion'
  for (const row of rows) row.forEach((t, i) => before(row, i) && counts.set(t.col, [...(counts.get(t.col) ?? []), number(t)!]))
  // 1, 2, 3 down the side, perhaps from 1 again for the next player
  const counting = [...counts].filter(([, ns]) => ns.length > 1 && ns.every((n, i) => n === 1 || n === (ns[i - 1] ?? 0) + 1)).map(([col]) => col)
  return rows.map((row) => row.filter((t, i) => !(counting.includes(t.col) && before(row, i)))).filter((row) => row.length)
}

// ---- layouts -------------------------------------------------------------------------------------------

/** Who a row or column belongs to. `weight`: a player beats an unknown name, which beats a role. */
interface Label { key: string; label: string; player: string | null; other?: boolean; weight: 0 | 1 | 2 | 3; role?: Role }
type Entry = Group['champions'][number]

/** What one way of reading the table gives, and how much of the table it explains. */
class Attempt {
  groups = new Map<string, Group>()
  ratings = new Map<string, string>()
  guesses = new Map<string, string>()
  lost: string[] = []
  roles = false
  score = 0
  known: Known
  others: Set<string>
  constructor(known: Known) {
    this.known = known
    this.others = namesOf(known.others)
  }
  /** A role means that player of `who`. Next to an unknown name it only describes them. */
  label(t: Name, who: Who, role?: Role): Label {
    if (t.is === 'text') return { key: `? ${norm(t.text) || t.text} ${role ?? ''}`, label: role ? `${t.text}, ${role}` : t.text, player: null, other: this.others.has(norm(t.text)), weight: 2 }
    const person = t.is === 'player' ? t.person : this.known.people.find((p) => p.who === who && p.role === t.role)
    if (t.is === 'player' && t.typed) this.guesses.set(t.typed, t.person.name)
    if (person) return { key: person.id, label: person.name, player: person.id, ...(t.is === 'role' ? { weight: 1, role: t.role } : { weight: 3 }) }
    const { text, role: open } = t as Of<'role'>
    return { key: `? ${who} ${open}`, label: text, player: null, weight: 1, role: open }
  }
  /** The name a row starts with. Names there is no use for speak against this layout. */
  leader(names: Name[], who: Who): Label | null {
    const players = names.filter(is('player')), texts = names.filter(is('text')), roles = names.filter(is('role')) // the text next to the champions counts
    const best: Name | undefined = players.at(0) ?? texts.at(-1) ?? roles.at(0)
    for (const t of names) if (t.is === 'text' && t !== best) this.miss(t)
    this.score -= 2 * Math.max(0, players.length - 1, players.length ? 0 : roles.length - 1)
    return best ? this.label(best, who, roles[0]?.role) : null
  }
  name({ key, label, player, other = false }: Label) {
    if (!this.groups.has(key)) this.groups.set(key, { key, label, player, other, champions: [] })
    return this.groups.get(key)!
  }
  put(label: Label | null | undefined, c: Of<'champion'>, rating?: Rating | null): Entry {
    const entry: Entry = { name: c.name, rating: null }
    this.name(label ?? { key: '', label: '', player: null, weight: 0 }).champions.push(entry)
    this.score += (label ? (label.player ? 3 : 2) : 0.25) - (c.player ? 4 : 0)
    if (label?.weight === 1) this.roles = true
    if (c.typed) this.guesses.set(c.typed, c.name)
    if (rating) this.rate(entry, rating)
    return entry
  }
  rate(entry: Entry, { key, shown }: Rating) {
    entry.rating = key
    if (!this.ratings.has(key)) this.ratings.set(key, shown)
  }
  miss(t: Token) {
    if (t.is === 'text') this.lost.push(t.text)
    this.score -= t.is === 'text' ? 0.5 : 1
  }
  total() {
    return this.score - 2 * [...this.groups.values()].filter((g) => !g.champions.length).length
  }
}
type Layout = (rows: Token[][], to: Attempt, home: Who, owner: Label | null) => void

/** The heading of a column, or of the one it is merged with to its left. */
const nearest = <T,>(heads: Map<number, T>, col: number): T | undefined => {
  while (col >= 0 && !heads.has(col)) col--
  return heads.get(col)
}
/** A near miss of a champion where a name belongs, and a name that looks like a champion where a champion does. */
const asName = <T extends Found>(t: T): T => (t.is === 'champion' && t.typed ? { ...t, is: 'text', text: t.typed, also: undefined } : t)
const asChampion = (t: Token): Token => ((t.is === 'player' || t.is === 'text') && t.also ? { is: 'champion', ...t.also, ...(t.is === 'player' && { player: true }), col: t.col } : t)

/** Puts down the champions of one row. A rating belongs to the champion before it, or leads a list: "Main: Jayce, Gnar". */
function line(row: Token[], to: Attempt, lead: Rating | null, over = new Map<number, Rating>()) {
  const leading = row.slice(0, Math.max(0, row.findIndex(isChampion))).some(isRating)
  let last: { entry: Entry; col: number } | null = null
  return {
    champion(t: Of<'champion'>, label: Label | null | undefined) {
      last = { entry: to.put(label, t, lead ?? nearest(over, t.col)), col: t.col }
    },
    rating(t: Rating) {
      if (t.leads || leading) lead = t
      else if (last && t.col - last.col < 3) to.rate(last.entry, t)
      else to.miss(t)
      last = null
    },
    lead: () => lead, // merged cells: it also counts for the rows below
  }
}

/** "Acorn | Jayce | S", "Acorn | Jayce | Gnar | Ornn", "Acorn: Jayce, Gnar", or a name with its champions below. */
const byRow: Layout = (rows, to, home, owner) => {
  let who = home, lead: Rating | null = null, over = new Map<number, Rating>()
  let owners = new Map<number, Label>(owner && [[-1, owner]]) // column -> whose champions stand there and to the right of it
  let beside = false // the last name has a column of its own, so that player's other rows start to the right of it
  const firsts = rows.filter((row) => row.slice(1).some(isChampion)).map((row) => row[0])
  const looks = firsts.filter(isChampion) // where the names stand, even if some or all of them look like champions
  const column = (firsts.find(isName) ?? looks.find((t) => t.typo && looks.every((o) => o.typed || o.col !== t.col)))?.col
  const heads = (row: Token[], i: number) => i > 0 && isName(row[i]) && row[i + 1]?.is === 'champion'
  const second = new Set(rows.flatMap((row) => row.filter((t, i) => heads(row, i) && row.slice(0, i).some(isChampion) && t.is === 'player' && !t.also).map((t) => t.col))) // names of a table beside the first
  for (const cells of rows) {
    const row = cells.map((t, i) => {
      if (!i) return t.col === column && cells.slice(1).some(isChampion) ? asName(t) : t
      return t.col - cells[i - 1].col < 2 && !second.has(t.col) && cells.slice(0, i).some(is('player', 'champion')) ? asChampion(t) : t // after a gap it names the next table
    })
    const champions = row.filter(isChampion), start = champions.length ? row.indexOf(champions[0]) : row.length
    if (!champions.length && row.some(isRating) && !row.some(isName)) {
      over = new Map(row.filter(isRating).map((r) => [r.col, r])) // "Player | Main | Ready"
      continue
    }
    for (const t of row) if (t.is === 'team') who = t.who
    if (!champions.length && new Set(row.filter(is('player', 'text')).map((t) => t.col)).size > 1) {
      row.forEach((t) => to.miss(t)) // the headings of columns
      owners = new Map()
      continue
    }
    const names = row.slice(0, start).filter(isName)
    const behind = names.length ? undefined : row.find((t, i): t is Of<'player'> => t.is === 'player' && !t.also && !row.slice(i).some(isChampion)) // "Jayce | Acorn | S"
    const own = behind ? to.label(behind, who) : to.leader(names, who)
    if (own) {
      const { col } = behind ?? names[0]
      owners = new Map(owners.has(col) ? [...owners, [col, own]] : [[col, own]])
      beside = champions.some((c) => c.col > col)
      to.name(own)
    }
    let put = line(row, to, own ? null : lead, over)
    row.forEach((t, i) => {
      if (t.is === 'rating') put.rating(t)
      else if (t.is === 'champion') {
        if (!own && beside && (!nearest(owners, t.col) || owners.has(t.col))) to.score -= 2 // not that player's row, then
        put.champion(t, behind ? own : nearest(owners, t.col))
      } else if (i <= start || t === behind || t.is === 'team') return
      else if (t.is === 'player' || (heads(row, i) && (second.has(t.col) || t.col - row[i - 1].col > 1))) {
        owners.set(t.col, to.label(t, who))
        put = line(row.slice(i), to, null, over)
      } else if (t.is === 'text') to.miss(t)
    })
    lead = put.lead()
  }
}

/** Names across the top, champions below. Ratings may stand beside each champion or down the side. */
const byColumn: Layout = (rows, to, home) => {
  let heads = new Map<number, Label>(), sides = new Map<number, Who>(), body = true, lead: Rating | null = null
  for (const row of rows) {
    if (row.some(is('player', 'role', 'text', 'team')) && !row.some((t) => t.is === 'champion' && !t.typed)) {
      const names = row.map(asName).filter(isName)
      const title = heads.size === 1 && [...heads.values()][0].weight === 2 && names.length > 1 // a line of text above the real headings
      if (body || title) heads = new Map()
      if (body) sides = new Map()
      body = false
      lead = null
      for (const t of row) {
        if (t.is === 'team') sides.set(t.col, t.who)
        else if (t.is === 'rating') to.miss(t)
      }
      for (const t of names) {
        const old = heads.get(t.col), next = to.label(t, nearest(sides, t.col) ?? home, old?.role)
        if (old && Math.min(old.weight, next.weight) > 1) to.name(old) // with nothing below it
        if (!old || next.weight >= old.weight) heads.set(t.col, next)
      }
      continue
    }
    if (!body) heads.forEach((label) => to.name(label))
    body = true
    const put = line(row, to, lead)
    for (const t of row.map(asChampion)) {
      if (t.is === 'champion') put.champion(t, nearest(heads, t.col))
      else if (t.is === 'rating') put.rating(t)
      else to.miss(t)
    }
    lead = put.lead()
  }
  if (!body) heads.forEach((label) => to.name(label))
}

/** Players along one edge, champions along the other, and a rating or a tick where they meet. */
const crossed: Layout = (rows, to, home) => {
  let people = new Map<number, Label>(), picks = new Map<number, Of<'champion'>>()
  for (const cells of rows) {
    const ratings = cells.filter(isRating), row = ratings.length && picks.size ? cells.map(asName) : cells
    const champions = row.filter(isChampion), names = row.filter(isName)
    if (picks.size && names.length === 1 && row.length === 1) continue // someone without a single tick
    if (!ratings.length && champions.length > 1 && names.length < 2) {
      picks = new Map(champions.map((c) => [c.col, c]))
      people = new Map()
    } else if (!ratings.length && names.length && champions.every((c) => c.typed)) {
      people = new Map(row.map(asName).filter(isName).map((t) => [t.col, to.label(t, home)]))
      people.forEach((label) => to.name(label))
      picks = new Map()
    } else if (ratings.length && (champions.length === 1 || names.length)) {
      const down = names.length ? to.leader(names, home) : null
      for (const r of ratings) {
        const c = people.size ? champions[0] : picks.get(r.col), label = people.size ? people.get(r.col) : down
        if (c && label) to.put(label, c, r)
        else to.miss(r)
      }
    } else row.forEach((t) => to.miss(t))
  }
}

/**
 * Tries each layout and keeps the one that explains most of the paste. `home` is the team that roles like "Top" belong to,
 * `owner` the player who gets champions that come without a name.
 */
export function readPools(text: string, known: Known, { home = 'us', owner = null }: { home?: Who; owner?: string | null } = {}): Reading {
  const self = known.people.find((p) => p.id === owner), rows = rowsOf(text, known, !!self)
  const [best] = [byRow, byColumn, crossed].map((layout) => {
    const attempt = new Attempt(known)
    layout(rows, attempt, home, self ? { key: self.id, label: self.name, player: self.id, weight: 3 } : null)
    return attempt
  }).sort((a, b) => b.total() - a.total())
  const unseen = new Set(known.unseen), groups = [...best.groups.values()]
  const once = (all: Entry[]) => {
    const found = new Map<string, Entry>()
    for (const c of all) found.set(c.name, { ...c, rating: c.rating ?? found.get(c.name)?.rating ?? null }) // the last rating counts
    return [...found.values()]
  }
  return {
    groups: groups.map((g) => ({ ...g, champions: once(g.champions) })).filter((g) => g.champions.length),
    ratings: [...best.ratings].map(([key, shown]) => ({ key, shown, level: LEVEL.get(key)! })),
    guesses: [...best.guesses],
    unseen: [...new Set(groups.flatMap((g) => g.champions.map((c) => c.name)))].filter((c) => unseen.has(c)),
    lost: [...new Set([...best.lost, ...groups.flatMap((g) => (g.player || g.champions.length ? [] : g.label))])], // a name with no champions, too
    roles: best.roles,
  }
}

// ---- who has what ----------------------------------------------------------------------------------------

/** The roles of the players who have a champion, main or ready. For one nobody has brought to stage that's all we know. */
export function rolesOf(pools: Edits['pools'], lineups: ByRole<{ id: string }>[]): Record<string, ByRole<number>> {
  const out: Record<string, ByRole<number>> = {}
  for (const [role, player] of lineups.flatMap((lineup) => Object.entries(lineup) as [Role, { id: string }][]))
    for (const [champion, level] of Object.entries(pools[player.id] ?? {})) if (level !== 'off') (out[champion] ??= {})[role] = 1
  return out
}

// ---- what a paste changes --------------------------------------------------------------------------------

export type PoolChanges = Record<string, Record<string, Level | null>> // player id -> champion -> level. null: back to the data
export type Stage = Record<string, number> // champion -> stage games in the role the player has now

/** The champions a player is comfortable on: enough stage games, or added by the coach. */
export const comfortOf = (levels: Record<string, Level | null> = {}, stage: Stage = {}, comfort: number) =>
  [...new Set([...Object.keys(stage), ...Object.keys(levels)])].filter((c) => (levels[c] ? levels[c] !== 'off' : stage[c] >= comfort))

/**
 * The changes that would make the pools match the paste. Champions that count as comfort champions anyway are left alone.
 * With `rest` 'off' the paste is the whole pool, so everything else the player has is taken out.
 */
export function poolChanges(wishes: Map<string, Map<string, Level>>, pools: Edits['pools'], stage: Record<string, Stage>, comfort: number, rest: 'keep' | 'off'): PoolChanges {
  const out: PoolChanges = {}
  for (const [player, wish] of wishes) {
    const now = pools[player] ?? {}, played = stage[player] ?? {}, changes: Record<string, Level | null> = {}
    for (const [champion, level] of wish) {
      const anyway = !now[champion] && (level === 'ready' ? played[champion] >= comfort : level === 'off' && !played[champion])
      if (now[champion] !== level && !anyway) changes[champion] = level
    }
    if (rest === 'off') {
      for (const champion of new Set([...Object.keys(played), ...Object.keys(now)])) {
        if (wish.has(champion) || now[champion] === 'off') continue
        if (!played[champion]) changes[champion] = null
        else if (now[champion] || played[champion] >= comfort) changes[champion] = 'off'
      }
    }
    if (Object.keys(changes).length) out[player] = changes
  }
  return out
}

/** The pools with some changes made. */
export function withChanges(pools: Edits['pools'], changes: PoolChanges): Edits['pools'] {
  const next = Object.entries(changes).map(([player, levels]) => [player, Object.fromEntries(Object.entries({ ...pools[player], ...levels }).filter(([, level]) => level))] as const)
  return Object.fromEntries(Object.entries({ ...pools, ...Object.fromEntries(next) }).filter(([, levels]) => Object.keys(levels).length)) as Edits['pools']
}

/** Takes a paste back, except where the coach has changed something since. */
export function undoChanges(changes: PoolChanges, before: Edits['pools'], now: Edits['pools']): PoolChanges {
  return Object.fromEntries(Object.entries(changes).map(([player, levels]) => [
    player,
    Object.fromEntries(Object.entries(levels).filter(([c, level]) => (now[player]?.[c] ?? null) === level).map(([c]) => [c, before[player]?.[c] ?? null])),
  ]))
}
