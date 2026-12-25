import assert from 'node:assert/strict'
import { test } from 'node:test'
import { poolChanges, readPools, rolesOf, undoChanges } from '../src/lib/pools.ts'
import { known } from './league.ts'

const nameOf = (id: string | null) => known.people.find((p) => p.id === id)?.name

/** The paste as { player: "Jayce main, Gnar" }. A name nobody knows keeps its quotes. */
function read(text: string, options?: Parameters<typeof readPools>[2]) {
  const r = readPools(text, known, options)
  const level = (key: string | null) => r.ratings.find((x) => x.key === key)?.level
  return Object.fromEntries(r.groups.map((g) => [nameOf(g.player) ?? `“${g.label}”`, g.champions.map((c) => [c.name, level(c.rating)].filter(Boolean).join(' ')).join(', ')]))
}
const rows = (...lines: string[]) => lines.join('\n')

// ---- what people copy from a spreadsheet ----

test('one row per player and champion, with a rating and a heading', () => {
  assert.deepEqual(read(rows('Player\tChampion\tRating', 'Acorn\tJayce\tS', 'Acorn\tGnar\tA', 'Anvil\tLee Sin\tmain', 'Anvil\tVi\tno')), {
    Acorn: 'Jayce main, Gnar ready', Anvil: 'Lee Sin main, Vi off',
  })
})

test('the same without heading or ratings', () => {
  assert.deepEqual(read(rows('Acorn\tJayce', 'Acorn\tGnar', 'Anvil\tLee Sin')), { Acorn: 'Jayce, Gnar', Anvil: 'Lee Sin' })
})

test('merged player cells: the name only stands in the first row', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tS', '\tGnar\tA', '\tOrnn\t', 'Anvil\tVi\tS', '\tSejuani\tB')), {
    Acorn: 'Jayce main, Gnar ready, Ornn', Anvil: 'Vi main, Sejuani ready',
  })
})

test('one row per player, champions across', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tGnar\tK\'Sante\t', 'Anvil\tLee Sin\tVi\t\t', 'Apricot\tAzir\tAhri\tOrianna\tViktor')), {
    Acorn: "Jayce, Gnar, K'Sante", Anvil: 'Lee Sin, Vi', Apricot: 'Azir, Ahri, Orianna, Viktor',
  })
})

test('role, player and a list in one cell', () => {
  assert.deepEqual(read(rows('Role\tPlayer\tPool', 'Top\tAcorn\tJayce, Gnar, Ornn', 'JG\tAnvil\tVi / Sejuani')), { Acorn: 'Jayce, Gnar, Ornn', Anvil: 'Vi, Sejuani' })
})

test('one column per player, champions below', () => {
  assert.deepEqual(read(rows('Acorn\tAnvil\tApricot', 'Jayce\tVi\tAzir', 'Gnar\tLee Sin\tAhri', '\tWukong\t')), {
    Acorn: 'Jayce, Gnar', Anvil: 'Vi, Lee Sin, Wukong', Apricot: 'Azir, Ahri',
  })
})

test('columns headed by role belong to our team', () => {
  const text = rows('Top\tJungle\tMid\tADC\tSupport', 'Jayce\tVi\tAzir\tJinx\tRell', 'Gnar\tWukong\tAhri\tKai\'Sa\tNami')
  assert.deepEqual(read(text), { Acorn: 'Jayce, Gnar', Anvil: 'Vi, Wukong', Apricot: 'Azir, Ahri', Banjo: "Jinx, Kai'Sa", Barnacle: 'Rell, Nami' })
  assert.equal(readPools(text, known).roles, true)
  assert.deepEqual(Object.keys(read(text, { home: 'them' })), ['Fiddle', 'Gadget', 'Goblet', 'Igloo', 'Jigsaw'])
})

test('a rating beside each champion, under a merged name', () => {
  assert.deepEqual(read(rows('Acorn\t\tAnvil\t', 'Jayce\tS\tVi\tA', 'Gnar\tB\tLee Sin\tS', 'Sion\tD\t\t')), {
    Acorn: 'Jayce main, Gnar ready, Sion off', Anvil: 'Vi ready, Lee Sin main',
  })
})

test('tiers down the side, players across', () => {
  assert.deepEqual(read(rows('\tAcorn\tAnvil', 'S\tJayce, Gnar\tVi', 'A\tOrnn\tLee Sin, Wukong', '\tRumble\t', 'C\tSion\t')), {
    Acorn: 'Jayce main, Gnar main, Ornn ready, Rumble ready, Sion off', Anvil: 'Vi main, Lee Sin ready, Wukong ready',
  })
})

test('a column for each rating', () => {
  assert.deepEqual(read(rows('Player\tMain\tReady\tWon\'t play', 'Acorn\tJayce, Gnar\tOrnn\tSion', 'Anvil\tVi\tLee Sin\t')), {
    Acorn: 'Jayce main, Gnar main, Ornn ready, Sion off', Anvil: 'Vi main, Lee Sin ready',
  })
})

test('a merged heading over several columns of champions', () => {
  assert.deepEqual(read(rows('\tComfort\t\tLearning\t', 'Acorn\tJayce\tGnar\tOrnn\tSion', 'Anvil\tVi\t\tZac\t')), {
    Acorn: 'Jayce ready, Gnar ready, Ornn off, Sion off', Anvil: 'Vi ready, Zac off',
  })
})

test('line breaks inside a cell', () => {
  assert.deepEqual(read('Acorn\t"Jayce\nGnar\nK\'Sante"\nAnvil\t"Vi\nLee Sin"'), { Acorn: "Jayce, Gnar, K'Sante", Anvil: 'Vi, Lee Sin' })
})

test('champions down the side, players across, ratings where they meet', () => {
  assert.deepEqual(read(rows('Champion\tAcorn\tAnvil\tApricot', 'Jayce\tS\t\tA', 'Vi\t\tS\t', 'Sylas\t\tB\tS', 'Gragas\tC\tA\t')), {
    Acorn: 'Jayce main, Gragas off', Anvil: 'Vi main, Sylas ready, Gragas ready', Apricot: 'Jayce ready, Sylas main',
  })
})

test('players down the side, champions across, an x where they play it', () => {
  assert.deepEqual(read(rows('\tJayce\tGnar\tVi\tLee Sin', 'Acorn\tx\tx\t\t', 'Anvil\t\t\tx\tx')), { Acorn: 'Jayce ready, Gnar ready', Anvil: 'Vi ready, Lee Sin ready' })
})

test('tick boxes', () => {
  assert.deepEqual(read(rows('Champion\tAcorn\tAnvil', 'Jayce\tTRUE\tFALSE', 'Vi\tFALSE\tTRUE', 'Ornn\t✔️\t✗')), {
    Acorn: 'Jayce ready, Ornn ready', Anvil: 'Vi ready, Ornn off',
  })
})

test('a scale from 1 to 5', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\t5', 'Acorn\tGnar\t4/5', 'Acorn\tOrnn\t3', 'Acorn\tSion\t1')), { Acorn: 'Jayce main, Gnar ready, Ornn ready, Sion off' })
})

test('games played are not ratings', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\t25', 'Acorn\tGnar\t4', 'Anvil\tVi\t12')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi' })
  assert.deepEqual(read(rows('Player\tChampion\tGames\tTier', 'Acorn\tJayce\t3\tS', 'Acorn\tGnar\t2\tA')), { Acorn: 'Jayce main, Gnar ready' })
  assert.deepEqual(read('Acorn: Jayce 12-4, Gnar 56% WR, Ornn 3 games'), { Acorn: 'Jayce, Gnar, Ornn' })
})

test('a notes column is left alone, loose remarks are listed', () => {
  assert.deepEqual(readPools(rows('Player\tChampion\tNotes', 'Acorn\tJayce\tgood into Renekton', 'Acorn\tGnar\t'), known).lost, [])
  const r = readPools(rows('Acorn\tJayce\tgood into Renekton', 'Acorn\tGnar\t'), known)
  assert.deepEqual(r.lost, ['good into Renekton'])
  assert.equal(r.groups[0].champions.length, 2)
  assert.deepEqual(readPools(rows('Acorn', 'Jayce', 'Kaaissaa'), known).lost, ['Kaaissaa']) // too many typos, or a name with nothing below it
})

test('priority numbers down the side', () => {
  assert.deepEqual(read(rows('#\tAcorn\tAnvil', '1\tJayce\tVi', '2\tGnar\tWukong', '3\tOrnn\tZac')), { Acorn: 'Jayce, Gnar, Ornn', Anvil: 'Vi, Wukong, Zac' })
})

test('a title above the table', () => {
  assert.deepEqual(read(rows('Pools week 3\t\t', 'Acorn\tAnvil\tApricot', 'Jayce\tVi\tAzir')), { Acorn: 'Jayce', Anvil: 'Vi', Apricot: 'Azir' })
  assert.deepEqual(read(rows('Pools week 3\t\t', 'Top\tJungle\tMid', 'Jayce\tVi\tAzir')), { Acorn: 'Jayce', Anvil: 'Vi', Apricot: 'Azir' })
})

test('both teams, one table under the other', () => {
  assert.deepEqual(read(rows('Copper Foxes\t\t', 'Top\tJungle\tMid', 'Jayce\tVi\tAzir', '\t\t', 'Lantern Row\t\t', 'Top\tJungle\tMid', 'Gnar\tZac\tAhri')), {
    Acorn: 'Jayce', Anvil: 'Vi', Apricot: 'Azir', Fiddle: 'Gnar', Gadget: 'Zac', Goblet: 'Ahri',
  })
})

test('both teams side by side', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tGnar\t\tFiddle\tOrnn\tSion', 'Anvil\tVi\t\t\tGadget\tZac\tMaokai')), {
    Acorn: 'Jayce, Gnar', Fiddle: 'Ornn, Sion', Anvil: 'Vi', Gadget: 'Zac, Maokai',
  })
})

test('champion first, player second', () => {
  assert.deepEqual(read(rows('Champion\tPlayer\tTier', 'Jayce\tAcorn\tS', 'Vi\tAnvil\tA', 'Gnar\tAcorn\tB')), { Acorn: 'Jayce main, Gnar ready', Anvil: 'Vi ready' })
})

test('numbered headings and numbered places are not ratings', () => {
  assert.deepEqual(read(rows('Player\tChampion 1\tChampion 2\tChampion 3', 'Acorn\tJayce\tGnar\tOrnn', 'Anvil\tVi\tZac\t')), { Acorn: 'Jayce, Gnar, Ornn', Anvil: 'Vi, Zac' })
  assert.deepEqual(read(rows('Player\tMain 1\tMain 2\tReady 1', 'Acorn\tJayce\tGnar\tOrnn')), { Acorn: 'Jayce main, Gnar main, Ornn ready' })
  assert.deepEqual(read(rows('Acorn\t1\tJayce', '\t2\tGnar', '\t3\tOrnn', 'Anvil\t1\tVi', '\t2\tZac')), { Acorn: 'Jayce, Gnar, Ornn', Anvil: 'Vi, Zac' })
  assert.deepEqual(read(rows('1\tAcorn\tJayce\tGnar', '2\tAnvil\tVi', '3\tApricot\tAzir')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi', Apricot: 'Azir' })
})

test('ratings that stand before their champion', () => {
  assert.deepEqual(read(rows('Tier\tPlayer\tChampion', 'S\tAcorn\tJayce', 'A\tAcorn\tGnar', 'S\tAnvil\tVi')), { Acorn: 'Jayce main, Gnar ready', Anvil: 'Vi main' })
  assert.deepEqual(read('Acorn: S Jayce, A Gnar, C Sion'), { Acorn: 'Jayce main, Gnar ready, Sion off' })
  assert.deepEqual(read(rows('S\tJayce\tGnar', 'A\tOrnn\t', '\tSion\t'), { owner: 'p0' }), { Acorn: 'Jayce main, Gnar main, Ornn ready, Sion ready' })
})

test('statistics beside each champion', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\t12\t58%\tGnar\t5\t40%', 'Anvil\tVi\t9\t67%\tZac\t2\t50%')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi, Zac' })
})

test('a role above each name', () => {
  assert.deepEqual(read(rows('Top\tJungle\tMid', 'Acorn\tBiggles\tApricot', 'Jayce\tVi\tAzir', 'Gnar\tZac\tAhri')), { Acorn: 'Jayce, Gnar', '“Biggles, jungle”': 'Vi, Zac', Apricot: 'Azir, Ahri' })
  assert.deepEqual(read(rows('Acorn (top)\tAnvil (jungle)', 'Jayce\tVi')), { Acorn: 'Jayce', Anvil: 'Vi' })
  assert.equal(readPools(rows('Acorn (top)\tAnvil (jungle)', 'Jayce\tVi'), known).roles, false)
})

test('“no” is a rating, “No.” a number', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tno\tGnar\tno', 'Anvil\tVi\tyes\tZac\tno')), { Acorn: 'Jayce off, Gnar off', Anvil: 'Vi ready, Zac off' })
  assert.deepEqual(read(rows('No.\tPlayer\tChampion', '1\tAcorn\tJayce', '2\tAcorn\tGnar', '3\tAnvil\tVi')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi' })
})

test('names nobody knows that look like champions', () => {
  assert.deepEqual(read(rows('**Sonar**', '- Galio - A', '- Annie - S')), { '“Sonar”': 'Galio ready, Annie main' })
  assert.deepEqual(read('Sonar: Aphelios (D), Bard (S)'), { '“Sonar”': 'Aphelios off, Bard main' })
  assert.deepEqual(read(rows('Sonar\tGalio', 'Sonar\tAnnie', 'Corkie\tJinx')), { '“Sonar”': 'Galio, Annie', '“Corkie”': 'Jinx' })
  assert.deepEqual(read(rows('\tGalio\tAnnie\tJinx', 'Sonar\tx\tx\t', 'Acorn\t\t\tx')), { '“Sonar”': 'Galio ready, Annie ready', Acorn: 'Jinx ready' })
  assert.deepEqual(read(rows('Acorn', 'Jayce', 'Gnar', '', 'Sonar', 'Galio', 'Annie')), { Acorn: 'Jayce, Gnar', '“Sonar”': 'Galio, Annie' })
  assert.deepEqual(read(rows('Anie', 'Galio', 'Ahri'), { owner: 'p2' }), { Apricot: 'Annie, Galio, Ahri' }) // no name needed here
})

test('players of other teams are names, not typos', () => {
  const league = { ...known, others: ['Manna', 'Bell', 'Twist'] }
  const groups = (text: string) => readPools(text, league).groups.map((g) => [g.label, g.player, g.champions.map((c) => c.name).join(', ')])
  assert.deepEqual(groups(rows('Manna\tGnar\tSion', 'Acorn\tJayce')), [['Manna', null, 'Gnar, Sion'], ['Acorn', 'p0', 'Jayce']])
  assert.deepEqual(groups(rows('Barnacle\tRell\tNami', '', 'Manna', 'Gnar', 'Sion', 'Bell', 'Vi')), [['Barnacle', 'p4', 'Rell, Nami'], ['Manna', null, 'Gnar, Sion'], ['Bell', null, 'Vi']])
  assert.deepEqual(groups(rows('Apricot', 'Azir', 'Twist', 'Ahri')), [['Apricot', 'p2', 'Azir, Twisted Fate, Ahri']]) // but this one is short for Twisted Fate
})

test('two tables beside each other with merged names', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tS\t\tFiddle\tOrnn\tA', '\tGnar\tA\t\t\tJax\tS', 'Anvil\tVi\tS\t\tBiggles\tAzir\tB', '\tZac\t\t\t\tAhri\t')), {
    Acorn: 'Jayce main, Gnar ready', Fiddle: 'Ornn ready, Jax main', Anvil: 'Vi main, Zac', '“Biggles”': 'Azir ready, Ahri',
  })
  assert.deepEqual(read(rows('Acorn\tJayce\tFiddle\tOrnn', '\tGnar\tGadget\tVi', 'Anvil\tZac\t\tJax')), { Acorn: 'Jayce, Gnar', Fiddle: 'Ornn', Gadget: 'Vi, Jax', Anvil: 'Zac' })
  assert.deepEqual(read(rows('Top\tJayce\tGnar\t\tJungle\tVi', 'Mid\tAzir\tAhri\t\tBot\tJinx')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi', Apricot: 'Azir, Ahri', Banjo: 'Jinx' })
})

test('team tags, flags and roles beside the name', () => {
  assert.deepEqual(read(rows('LR Fiddle\tJayce', 'CF Acorn\tGnar', '🇰🇷 Anvil\tVi')), { Fiddle: 'Jayce', Acorn: 'Gnar', Anvil: 'Vi' })
  assert.deepEqual(read(rows('\t\tGnar\tOrnn\tVi', 'Top\tAcorn\tx\tx\t', 'Jungle\tAnvil\t\t\tx')), { Acorn: 'Gnar ready, Ornn ready', Anvil: 'Vi ready' })
})

test('a heading above each part of the pool', () => {
  assert.deepEqual(read(rows('Acorn', 'Main pool: Jayce, Gnar', 'Comfort: Ornn', 'Not playing: Sion', '', 'Anvil', 'Main: Vi')), { Acorn: 'Jayce main, Gnar main, Ornn ready, Sion off', Anvil: 'Vi main' })
  assert.deepEqual(read(rows('Main', 'Jayce', 'Gnar', 'Ready', 'Ornn'), { owner: 'p0' }), { Acorn: 'Jayce main, Gnar main, Ornn ready' })
})

test('a wide table with few ticks', () => {
  const across = known.champions.slice(0, 40)
  const text = rows(['', ...across].join('\t'), ...known.people.map((p, i) => [p.name, ...across.map((_, k) => (i < 3 && k % 15 === i ? 'x' : ''))].join('\t')))
  assert.deepEqual(read(text), { Acorn: 'Aatrox ready, Brand ready, Fiora ready', Anvil: 'Ahri ready, Braum ready, Galio ready', Apricot: 'Akali ready, Caitlyn ready, Gangplank ready' })
})

test('numbers in a table are ratings, whatever order they come in', () => {
  assert.deepEqual(read(rows('\tJayce\tGnar\tOrnn', 'Acorn\t1\t1\t5', 'Banjo\t2\t1\t4', 'Fiddle\t3\t1\t3')), { Acorn: 'Jayce off, Gnar off, Ornn main', Banjo: 'Jayce off, Gnar off, Ornn ready', Fiddle: 'Jayce ready, Gnar off, Ornn ready' })
})

test('the same champion twice', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tS', 'Acorn\tjayce\tA')), { Acorn: 'Jayce ready' }) // the last one counts
})

// ---- what people type in a chat or a note ----

test('a list per player', () => {
  assert.deepEqual(read(rows("Acorn: Jayce, Gnar, K'Sante", 'Anvil - Vi / Lee Sin / Wukong', 'Apricot = Azir; Ahri; Orianna')), {
    Acorn: "Jayce, Gnar, K'Sante", Anvil: 'Vi, Lee Sin, Wukong', Apricot: 'Azir, Ahri, Orianna',
  })
})

test('names on their own line, bullets below, bold names', () => {
  assert.deepEqual(read(rows('**Acorn**', '- Jayce', '- Gnar', '', '**Anvil:**', '• Vi', '• Lee Sin (needs work)')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi, Lee Sin' })
})

test('numbered lists', () => {
  assert.deepEqual(read(rows('Acorn', '1. Jayce', '2. Gnar', 'Anvil', '1) Vi', '2) Zac')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi, Zac' })
})

test('ratings in the text', () => {
  assert.deepEqual(read('Acorn: Jayce (S), Gnar (A), Sion (no)'), { Acorn: 'Jayce main, Gnar ready, Sion off' })
  assert.deepEqual(read('Acorn (top): Jayce, Gnar and Ornn'), { Acorn: 'Jayce, Gnar, Ornn' })
  assert.deepEqual(read('Acorn: Jayce + Gnar & Ornn'), { Acorn: 'Jayce, Gnar, Ornn' })
  assert.deepEqual(read(rows('Acorn: Jayce, Gnar,', '  Ornn, Sion', 'Anvil: Vi')), { Acorn: 'Jayce, Gnar, Ornn, Sion', Anvil: 'Vi' }) // a line that wrapped
  assert.deepEqual(read('Acorn: Main: Jayce, Gnar | Can play: Ornn | Learning: Sion'), { Acorn: 'Jayce main, Gnar main, Ornn ready, Sion off' })
  assert.deepEqual(read(rows('Acorn', 'Jayce - main', 'Gnar - ready', 'Sion - won’t play')), { Acorn: 'Jayce main, Gnar ready, Sion off' })
  assert.deepEqual(read(rows('Acorn', 'Main: Jayce, Gnar', 'Ready: Ornn', 'Anvil', 'Main: Vi; Ready: Zac, Maokai')), {
    Acorn: 'Jayce main, Gnar main, Ornn ready', Anvil: 'Vi main, Zac ready, Maokai ready',
  })
})

test('only spaces between names', () => {
  assert.deepEqual(read(rows('Acorn Jayce Gnar', 'Anvil Lee Sin Xin Zhao Vi')), { Acorn: 'Jayce, Gnar', Anvil: 'Lee Sin, Xin Zhao, Vi' })
  assert.deepEqual(read(rows('Acorn     Anvil      Apricot', 'Jayce     Lee Sin    Azir', 'Gnar      Vi         Ahri')), { Acorn: 'Jayce, Gnar', Anvil: 'Lee Sin, Vi', Apricot: 'Azir, Ahri' })
})

test('files with commas or semicolons', () => {
  assert.deepEqual(read(rows('player,champion,rating', 'Acorn,"Cho\'Gath",S', 'Anvil,"Lee Sin",A')), { Acorn: "Cho'Gath main", Anvil: 'Lee Sin ready' })
  assert.deepEqual(read(rows('Acorn;Anvil', 'Jayce;Vi', 'Gnar;Zac')), { Acorn: 'Jayce, Gnar', Anvil: 'Vi, Zac' })
})

test('a Markdown table', () => {
  assert.deepEqual(read(rows('| Player | Champion | Rating |', '|---|---|---|', '| Acorn | Jayce | S |', '| Anvil | Vi | A |')), { Acorn: 'Jayce main', Anvil: 'Vi ready' })
})

test('Windows line ends, no-break spaces and wide punctuation', () => {
  assert.deepEqual(read('Acorn\tJayce\t\r\nAnvil\tLee\u00a0Sin\t\r\n'), { Acorn: 'Jayce', Anvil: 'Lee Sin' })
  assert.deepEqual(read('Acorn：Jayce，Gnar、Ornn'), { Acorn: 'Jayce, Gnar, Ornn' })
})

// ---- names ----

test('usual short forms', () => {
  assert.deepEqual(read("Banjo: MF, TF, J4, Kog, Cait, Ori, Renata, Wu, Ksante, LB, GP, TK, Ez, Naut, Sej, Asol"), {
    Banjo: "Miss Fortune, Twisted Fate, Jarvan IV, Kog'Maw, Caitlyn, Orianna, Renata Glasc, Wukong, K'Sante, LeBlanc, Gangplank, Tahm Kench, Ezreal, Nautilus, Sejuani, Aurelion Sol",
  })
})

test('case, spaces, dots and any kind of apostrophe', () => {
  assert.deepEqual(read("Banjo: kai sa, KAI'SA, Kha-Zix, dr mundo, Jarvan 4, K’Sante, leblanc, rek sai, XIN ZHAO"), {
    Banjo: "Kai'Sa, Kha'Zix, Dr. Mundo, Jarvan IV, K'Sante, LeBlanc, Rek'Sai, Xin Zhao",
  })
})

test('small typos are read and reported, unclear ones are not guessed', () => {
  const r = readPools('Acorn: Jaycee, Renektn, Oriana, Xiao Zhao, Tal, Ren, Blorp', known)
  assert.deepEqual(r.groups[0].champions.map((c) => c.name), ['Jayce', 'Renekton', 'Orianna', 'Xin Zhao'])
  assert.deepEqual(r.guesses, [['Jaycee', 'Jayce'], ['Renektn', 'Renekton'], ['Oriana', 'Orianna'], ['Xiao Zhao', 'Xin Zhao']])
  assert.deepEqual(r.lost, ['Tal', 'Ren', 'Blorp'])
})

test('champions nobody has played on stage count too, and are named', () => {
  const r = readPools('Anvil: Nunu (S), Vi, Master Yi', known)
  assert.deepEqual(r.groups[0].champions, [{ name: 'Nunu & Willump', rating: 's' }, { name: 'Vi', rating: null }, { name: 'Master Yi', rating: null }])
  assert.deepEqual(r.unseen, ['Nunu & Willump', 'Master Yi'])
  assert.deepEqual(read(rows('Acorn\tJayce', 'Anvil\tKatarina')), { Acorn: 'Jayce', Anvil: 'Katarina' }) // also when it's all somebody has
})

test('a player with a champion’s name', () => {
  assert.deepEqual(read(rows('Fiddle\tGnar\tOrnn', 'Gadget\tFiddle\tZac')), { Fiddle: 'Gnar, Ornn', Gadget: 'Fiddlesticks, Zac' })
  assert.deepEqual(read(rows('Fiddle\tGadget', 'Gnar\tFiddle', 'Ornn\tZac')), { Fiddle: 'Gnar, Ornn', Gadget: 'Fiddlesticks, Zac' })
})

test('an unknown player whose name is close to a champion', () => {
  assert.deepEqual(read(rows('Acorn\tJayce\tGnar', 'Sonar\tRell\tNami')), { Acorn: 'Jayce, Gnar', '“Sonar”': 'Rell, Nami' })
  assert.deepEqual(read(rows('Acorn\tSonar', 'Jayce\tRell', 'Gnar\tNami')), { Acorn: 'Jayce, Gnar', '“Sonar”': 'Rell, Nami' })
  assert.deepEqual(read(rows('Sonar\t\tAcorn\t', 'Rell\tS\tJayce\tA', '\t\tGnar\tB')), { '“Sonar”': 'Rell main', Acorn: 'Jayce ready, Gnar ready' })
})

test('unknown players keep the name they were given', () => {
  assert.deepEqual(read(rows('Biggles\tJayce\tGnar', 'Wobble\tVi\tZac')), { '“Biggles”': 'Jayce, Gnar', '“Wobble”': 'Vi, Zac' })
  assert.deepEqual(read(rows('Biggles\tWobble\tTwinkle', 'Jayce\tVi\tAzir', 'Gnar\tZac\tAhri')), { '“Biggles”': 'Jayce, Gnar', '“Wobble”': 'Vi, Zac', '“Twinkle”': 'Azir, Ahri' })
  assert.deepEqual(read(rows('Top\tBiggles\tJayce', 'Jungle\tAnvil\tVi')), { '“Biggles, top”': 'Jayce', Anvil: 'Vi' })
})

test('a team tag before the name, and a typo in it', () => {
  assert.deepEqual(read(rows('CF Acorn\tJayce', 'Copper Foxes Anvil\tVi', 'Aprikot\tAzir')), { Acorn: 'Jayce', Anvil: 'Vi', Apricot: 'Azir' })
})

test('champions without a name go to the player whose list is open', () => {
  assert.deepEqual(read('Jayce, Gnar, Ornn'), { '“”': 'Jayce, Gnar, Ornn' })
  assert.deepEqual(read('Jayce, Gnar, Ornn', { owner: 'p0' }), { Acorn: 'Jayce, Gnar, Ornn' })
  assert.deepEqual(read(rows('Jaycee', 'Gnar', 'Ornn S'), { owner: 'p15' }), { Fiddle: 'Jayce, Gnar, Ornn main' })
  assert.deepEqual(read(rows('Anvil\tVi', '\tZac'), { owner: 'p0' }), { Anvil: 'Vi, Zac' })
})

test('nothing, or nothing useful', () => {
  for (const text of ['', ' \n\t\n', 'hello there', '1\t2\t3', '"', '""""', '|||', 'constructor\t__proto__\ttoString'])
    assert.deepEqual(readPools(text, known).groups, [], JSON.stringify(text))
})

test('a very long paste is read in a moment', () => {
  const text = Array.from({ length: 4000 }, (_, i) => `Player ${i % 300}\tJayce\tS\tsome remark number ${i}`).join('\n')
  const start = performance.now()
  readPools(text, known)
  assert.ok(performance.now() - start < 1500, `${performance.now() - start} ms`)
})

test('nonsense takes no time either', () => {
  const start = performance.now()
  readPools(rows('Acorn\t'.repeat(400), ...Array(48).fill('Vi\t'.repeat(400))), known)
  readPools('Acorn\tJayce\t'.repeat(5000), known)
  readPools(`a${'*'.repeat(50_000)}b`, known)
  readPools(`"${'Jayce\t'.repeat(9000)}`, known) // a quote nobody closed
  readPools(Array.from({ length: 6000 }, (_, i) => `w${i.toString(36)}rd`).join('\n'), known)
  assert.ok(performance.now() - start < 3000)
})

// ---- who has what ----

test('a champion plays the roles of the players who have it ready', () => {
  const [ours, theirs] = [{ top: { id: 'p0' }, jungle: { id: 'p1' } }, { top: { id: 'p15' }, mid: { id: 'new:Somebody' } }]
  const pools = { p0: { Teemo: 'main', Jayce: 'off' }, 'new:Somebody': { Teemo: 'ready' }, p15: { Shaco: 'off' }, p1: { Shaco: 'ready' }, p99: { Yuumi: 'main' } } as const
  assert.deepEqual(rolesOf(pools, [ours, theirs]), { Teemo: { top: 1, mid: 1 }, Shaco: { jungle: 1 } }) // p99 isn't in either line-up
  assert.deepEqual(rolesOf({}, [ours, {}]), {})
})

// ---- what a paste changes ----

const wish = (levels: Record<string, 'main' | 'ready' | 'off'>) => new Map([['p0', new Map(Object.entries(levels))]])
const stage = { p0: { Jayce: 12, Gnar: 3, Sion: 1 } }

test('only what is different from the pool is changed', () => {
  assert.deepEqual(poolChanges(wish({ Jayce: 'ready', Gnar: 'main', Sion: 'ready', Ornn: 'ready', Vi: 'off' }), {}, stage, 3, 'keep'), {
    p0: { Gnar: 'main', Sion: 'ready', Ornn: 'ready' },
  })
  assert.deepEqual(poolChanges(wish({ Jayce: 'ready' }), {}, stage, 3, 'keep'), {})
  assert.deepEqual(poolChanges(wish({ Jayce: 'ready' }), { p0: { Jayce: 'off' } }, stage, 3, 'keep'), { p0: { Jayce: 'ready' } })
})

test('a paste can be the whole pool', () => {
  assert.deepEqual(poolChanges(wish({ Jayce: 'ready' }), { p0: { Ornn: 'ready', Sion: 'main' } }, stage, 3, 'off'), { p0: { Gnar: 'off', Ornn: null, Sion: 'off' } })
})

test('undo brings back what was there, but not over later changes', () => {
  const before = { p0: { Ornn: 'ready' as const } }
  const changes = poolChanges(wish({ Ornn: 'main', Vi: 'ready', Gnar: 'main' }), before, stage, 3, 'keep')
  const now = { p0: { Ornn: 'main' as const, Vi: 'off' as const, Gnar: 'main' as const } } // the coach has changed Vi since
  assert.deepEqual(undoChanges(changes, before, now), { p0: { Ornn: 'ready', Gnar: null } })
})
