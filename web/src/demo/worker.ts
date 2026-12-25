/** The demo's engine room: Python in a web worker, so the page stays quick while a series is being simulated. */
import type { loadPyodide, PyodideConfig } from 'pyodide'
import { start, type Answer, type Kit, type Question } from './engine'

export type ToWorker = { kit: Kit } | { file: string; bytes: ArrayBuffer } | { stop: number } | Question
export type FromWorker = { ready: boolean } | Answer

const tell = (message: FromWorker) => postMessage(message)
onunhandledrejection = ({ reason }) => { // Python didn't start or broke down. An error in the app is an answer, like from a server
  console.error(reason)
  tell({ ready: false })
}

onmessage = ({ data }: MessageEvent<ToWorker>) => {
  if ('kit' in data) void open(data.kit)
  else if ('file' in data) arrived(data.file).put(data.bytes)
  else if ('stop' in data) stop.get(data.stop)?.()
  else ask(data)
}

// ---- starting ----

interface Slot { put: (bytes: ArrayBuffer) => void; bytes: Promise<ArrayBuffer> }
const files = new Map<string, Slot>()

/** The page downloads everything, so it can say how far that is. Files are handed out here once they're in. */
function arrived(url: string): Slot {
  let slot = files.get(url)
  if (!slot) {
    let put!: Slot['put']
    slot = { bytes: new Promise((resolve) => (put = resolve)), put: (bytes) => put(bytes) }
    files.set(url, slot)
  }
  return slot
}

async function open(kit: Kit) {
  slow = kit.slow
  self.fetch = async (url) => new Response(await arrived(String(url)).bytes, { headers: { 'Content-Type': 'application/wasm' } }) // only the .wasm needs its type
  const { loadPyodide: load } = (await import(/* @vite-ignore */ `${kit.pyodide}pyodide.mjs`)) as { loadPyodide: typeof loadPyodide }
  const bytes = async (url: string) => new Uint8Array(await arrived(url).bytes)
  const matches = new Blob([await bytes(kit.matches)]).stream().pipeThrough(new DecompressionStream('gzip'))
  engine = await start(
    load,
    { indexURL: kit.pyodide, stdLibURL: kit.library, lockFileContents: { info: kit.release, packages: {} } as PyodideConfig['lockFileContents'] },
    { packages: [await bytes(kit.packages)], code: await fetch(kit.code).then((r) => r.json()), matches: new Uint8Array(await new Response(matches).arrayBuffer()) },
  )
  tell({ ready: true })
  next()
}

// ---- answering ----

interface Job {
  id: number // of the question. Newer ones have higher numbers
  kind: string
  stream?: boolean
  go: () => void // starts it, or lets it go on after a pause
}
let engine: Awaited<ReturnType<typeof start>> | undefined
let slow: Kit['slow'] = []
let running: Job | undefined
const line: Job[] = [] // everything that could go on now
const newest = new Map<string, number>() // the last question of each kind
const stop = new Map<number, () => void>() // for every open question, how to end it early

/** Quick questions go first, so a plan doesn't hold up the rest. Then the slow ones, the most important kind first. What
 *  nobody is waiting for comes last: an earlier version of a slow question, and the rest of a stream. */
function place({ id, kind, stream }: Job) {
  const n = slow.indexOf(kind)
  return stream || (n >= 0 && newest.get(kind) !== id) ? Infinity : n
}
const goesFirst = (a: Job, b: Job) => place(a) < place(b) || (place(a) === place(b) && a.id > b.id)

/** One at a time: the first in line goes on. */
function next() {
  if (!engine || running || !line.length) return
  running = line.reduce((best, job) => (goesFirst(job, best) ? job : best))
  line.splice(line.indexOf(running), 1)
  running.go()
}

function rest(job: Job) {
  if (running === job) running = undefined
  next()
}

function ask(question: Question) {
  const gone = new Promise<void>((resolve) => stop.set(question.id, resolve))
  const go = () => void engine!.ask(question, (answer) => {
    tell(answer)
    if (!('part' in answer) || !answer.more) return
    job.stream = true // it stays open, and nothing else has to wait for its end
    rest(job)
  }, gone, () => pause(job)).then(() => {
    stop.delete(job.id)
    rest(job)
  })
  const job: Job = { id: question.id, kind: question.target.split('?')[0], go }
  newest.set(job.kind, job.id)
  line.push(job)
  next()
}

/** Called every tenth of a second during a simulation, which goes on when this is done. That needs a browser that can put
 *  WebAssembly on hold, such as Chrome and Edge from version 137 or Firefox from 153. In others it runs to its end. */
function pause(job: Job) {
  return new Promise<void>((go) => {
    job.go = go
    line.push(job)
    setTimeout(() => rest(job)) // not right away, to let new questions in
  })
}
