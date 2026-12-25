/** Builds the demo that runs entirely in the browser:  npm run build:demo  ->  web/dist-demo
 *
 *  Any web server for plain files can host the result. It holds the app, Pyodide (Python for the browser), the source of the
 *  fearless package and the public record of pro matches. Python runs here too: it reads those matches and answers the
 *  requests of the first screens, so those show at once while the simulator is still loading.
 *
 *  The licensed match data can't get in. Everything runs inside Pyodide, which can't see this computer's files and gets one
 *  file of games, the one in git. The build fails if a match isn't in that file, or if the folder ends up with a file that the
 *  build didn't put there. */
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { gzipSync } from 'node:zlib'
import { loadPyodide, version, type PyodideConfig } from 'pyodide'
import { build, runnerImport, type Plugin } from 'vite'
import { start, type Kit } from '../src/demo/engine.ts'

process.env.NODE_ENV = 'production' // or loading series.ts below would give the whole build React's development version
process.on('uncaughtException', (error) => { // by default Node prints the line that failed, and Pyodide's is a megabyte long
  console.error(`\nThe demo wasn’t built. ${error.message}`)
  process.exit(1)
})

const WEB = join(import.meta.dirname, '..')
const PACKAGE = join(WEB, '../src/fearless')
const PYODIDE = join(WEB, 'node_modules/pyodide')
const CACHE = join(WEB, 'node_modules/.cache/fearless-demo')
const OUT = join(WEB, 'dist-demo')
const read = (file: string) => new Uint8Array(readFileSync(file))
const hash = (content: Uint8Array) => createHash('sha256').update(content).digest('hex')

// ---- the parts: Python packages in the versions that Pyodide has, and our source ----

interface Package { file_name: string; sha256: string; version: string; depends: string[] }
const lock: { info: unknown; packages: Record<string, Package> } = JSON.parse(readFileSync(join(PYODIDE, 'pyodide-lock.json'), 'utf8'))
const UNUSED = ['httpx', 'jinja2'] // FastAPI wants them for its test client and for page templates

function needed(names: string[], found = new Map<string, Package>()) {
  for (const name of names.map((n) => n.replaceAll('_', '-')).filter((n) => !found.has(n) && !UNUSED.includes(n))) {
    found.set(name, lock.packages[name])
    needed(lock.packages[name].depends, found)
  }
  return found
}

async function wheel({ file_name, sha256 }: Package) {
  const file = join(CACHE, file_name)
  if (!existsSync(file)) {
    const response = await fetch(`https://cdn.jsdelivr.net/pyodide/v${version}/full/${file_name}`)
    if (!response.ok) throw new Error(`${file_name} couldn’t be downloaded (${response.status}).`)
    writeFileSync(file, await response.bytes())
  }
  if (hash(read(file)) !== sha256) throw new Error(`${file} is damaged. Delete it and build again.`)
  return read(file)
}

mkdirSync(CACHE, { recursive: true })
const packages = needed(['numpy', 'fastapi'])
const wheels = await Promise.all([...packages.values()].map(wheel))
const code = Object.fromEntries(readdirSync(PACKAGE).filter((f) => /\.(py|json)$/.test(f)).map((f) => [`src/fearless/${f}`, readFileSync(join(PACKAGE, f), 'utf8')]))
code['bridge.py'] = readFileSync(join(WEB, 'src/demo/bridge.py'), 'utf8')

// ---- try it out here: read the matches and answer the first screens ----

const config: PyodideConfig = { lockFileContents: { info: lock.info, packages: {} } as PyodideConfig['lockFileContents'], stdout: () => {} }
type Engine = Awaited<ReturnType<typeof start>>
let engine: Engine

async function ask(method: 'GET' | 'POST', target: string, question?: unknown) {
  const body = question === undefined ? '' : JSON.stringify(question)
  const parts: Uint8Array[] = []
  let status = 0
  await engine.ask({ id: 0, method, target, body }, (a) => {
    if ('status' in a) status = a.status
    if ('part' in a) parts.push(a.part)
  })
  const text = Buffer.concat(parts).toString()
  if (status !== 200) throw new Error(`${method} ${target} gave status ${status}: ${text}`)
  return { key: `${method} ${target} ${body}`, answer: JSON.parse(text) }
}

console.log('Reading the matches')
engine = await start(loadPyodide, config, { packages: wheels, code, games: read(join(PACKAGE, 'leaguepedia.tsv.gz')) })
engine.python.runPython(`
from fearless import config, data, leaguepedia
public = {leaguepedia.number("match", game["match"]) for game in leaguepedia.read(leaguepedia.SHIPPED).values()}
if config.SOURCE != "public" or data.get_store().series.keys() - public:
    raise ValueError("There are matches in here that aren't in leaguepedia.tsv.gz")
`)

console.log('Answering the first screens')
interface SeriesModule { newSeries(us: string, them: string): object; planRequest(meta: unknown, series: object, edits: object): { best_of: number } }
const { module: app } = await runnerImport<SeriesModule>('/src/lib/series.ts', { root: WEB, configFile: false, logLevel: 'error' })
const answers: Record<string, unknown> = {}
const slow: Kit['slow'] = ['/api/review', '/api/lookahead'] // in the draft room somebody waits for these, and only later for the next plan
async function prepare(...request: Parameters<typeof ask>) {
  const began = performance.now()
  const { key, answer } = await ask(...request)
  const kind = request[1].split('?')[0]
  if (performance.now() - began > 500 && !slow.includes(kind)) slow.push(kind)
  return (answers[key] = answer)
}
// These have to be what the pages ask for before anything is changed. Where they aren't, the page waits for the simulator.
// The order counts too: of two slow questions, the simulator later answers the kind that comes first here first.
const edits = { lineups: {}, pools: {} }
const meta = await prepare('GET', '/api/meta')
const { us, them } = meta
const series = app.planRequest(meta, app.newSeries(us, them), edits)
const plan = await prepare('POST', '/api/plan', series)
await prepare('POST', '/api/scout', { team: them, last: null, edits })
await prepare('POST', '/api/practice', { ...series, wants: {} })
await prepare('POST', '/api/counter', { ...series, role: plan.targets[0].role, strength: 'lean' })
// The draft room asks twice: right away, and again with the plan's bans once it has the plan.
const bans = plan.boards[`${plan.targets[0].role}:lean`].ban[0].map(([champion]: [string]) => champion)
for (const planned of [[], bans]) await prepare('POST', '/api/draft', { us, them, us_side: 'blue', first_side: 'blue', locked: [], bans_before: [], planned, edits, actions: [] })
await prepare('GET', '/api/proof')
await prepare('GET', '/api/evidence')
await prepare('GET', `/api/meetings?us=${us}&them=${them}`)
await prepare('GET', `/api/series?limit=40&team=${us}`)
const [latest] = await prepare('GET', `/api/series?limit=16&team=${us}`)
await prepare('GET', `/api/series/${latest.series_id}`)
const our = { us, best_of: series.best_of, edits } // the league page: a plan against every team, a minute's work for a visitor's computer
const { teams } = await prepare('POST', '/api/league', our)
for (const { id } of teams) await prepare('POST', '/api/league/row', { ...our, them: id })
await prepare('POST', '/api/league/ours', our)

// ---- pack it, and check that the packed version still answers the same ----

console.log('Packing')
engine.python.FS.writeFile('/app/pack.py', readFileSync(join(import.meta.dirname, 'pack.py'), 'utf8'))
const pack = engine.python.pyimport('pack')
const packed = {
  library: pack.library().toJs() as Uint8Array,
  packages: pack.packages().toJs() as Uint8Array,
  matches: engine.python.pyimport('bridge').keep().toJs() as Uint8Array,
}
const library = join(CACHE, 'library.zip')
writeFileSync(library, packed.library)
engine = await start(loadPyodide, { ...config, stdLibURL: library }, { packages: [packed.packages], code, matches: packed.matches })
const plain = (answer: object) => JSON.stringify({ ...answer, seconds: 0 }) // how long a plan took is never the same
for (const [target, question] of [['/api/meta'], ['/api/plan', series], ['/api/scout', { team: them, last: null, edits }], [`/api/series/${latest.series_id}`]] as const) {
  const { key, answer } = await ask(question ? 'POST' : 'GET', target, question)
  if (plain(answer) !== plain(answers[key] as object)) throw new Error(`Packed, ${target} answers differently.`)
}

// ---- the folder ----

const contents = new Map<string, Uint8Array>()
const add = (path: string, content: Uint8Array) => {
  contents.set(path, content)
  return path
}
const stamped = (name: string, ending: string, content: Uint8Array) => add(`engine/${name}-${hash(content).slice(0, 10)}${ending}`, content) // never mixed up with an older one the browser kept
const pyodide = `engine/pyodide-${version}/`
const parts = {
  library: stamped('library', '.zip', packed.library),
  packages: stamped('packages', '.zip', packed.packages),
  code: stamped('code', '.json', Buffer.from(JSON.stringify(code))),
  matches: stamped('matches', '.bin', gzipSync(packed.matches, { level: 9 })),
}
const files = [...Object.values(parts), add(`${pyodide}pyodide.asm.wasm`, read(join(PYODIDE, 'pyodide.asm.wasm')))]
const kit: Kit = { ...parts, pyodide, release: lock.info, slow, files, bytes: files.reduce((sum, path) => sum + contents.get(path)!.length, 0) }
for (const script of ['pyodide.mjs', 'pyodide.asm.mjs']) add(pyodide + script, read(join(PYODIDE, script)))
add('engine/LICENSES.txt', Buffer.from(`This folder contains software and match data by others. The software is unchanged, except that some Python files are compiled.

Pyodide ${version}, Mozilla Public License 2.0, https://github.com/pyodide/pyodide
Python, Python Software Foundation License, https://docs.python.org/3/license.html
${[...packages].map(([name, p]) => `${name} ${p.version}, https://pypi.org/project/${name}/${p.version}/`).join('\n')}

The licenses of the Python packages are inside the packages archive, in their .dist-info folders.


The file matches-*.bin has the games of leaguepedia.tsv.gz, read and counted for a quicker start, under the same licence.

${readFileSync(join(PACKAGE, 'leaguepedia.txt'), 'utf8')}`))

const demo: Plugin = {
  name: 'fearless-demo',
  transformIndexHtml: { order: 'pre', handler: (html) => html.replace('/src/main.tsx', '/src/demo/main.tsx') },
  resolveId: (id) => (id === 'virtual:demo' ? '\0virtual:demo' : null),
  load: (id) => (id === '\0virtual:demo' ? `export const kit = ${JSON.stringify(kit)}\nexport const answers = ${JSON.stringify(answers)}` : null),
}
await build({
  root: WEB, mode: 'demo', base: './', logLevel: 'warn', plugins: [demo], worker: { format: 'es' }, // './': it works in any folder of a site
  build: { outDir: OUT, emptyOutDir: true, chunkSizeWarningLimit: 1500 },
})
mkdirSync(join(OUT, pyodide), { recursive: true })
for (const [path, content] of contents) writeFileSync(join(OUT, path), content)

const built = readdirSync(OUT, { recursive: true, withFileTypes: true }).filter((f) => f.isFile()).map((f) => join(f.parentPath, f.name).slice(OUT.length + 1).replaceAll('\\', '/'))
const odd = built.filter((f) => !contents.has(f) && !/^(index\.html|favicon\.svg|assets\/[\w.-]+\.(js|css|woff2))$/.test(f))
if (odd.length) {
  rmSync(OUT, { recursive: true }) // so nobody puts it online
  throw new Error(`These files don’t belong in the demo: ${odd.join(', ')}`)
}
const size = built.reduce((sum, f) => sum + statSync(join(OUT, f)).size, 0)
console.log(`\n${built.length} files, ${(size / 1e6).toFixed(1)} MB in web/dist-demo. Look at it with:  npm run preview:demo`)
process.exit(0) // Python would keep Node waiting
