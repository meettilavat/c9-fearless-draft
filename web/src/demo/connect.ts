/** Sends the app's requests to Python in a web worker instead of a server. Import it before the app.
 *
 *  The app doesn't notice: `fetch` keeps working for `/api/`, streams included, and everything else goes to the network
 *  as usual. Answers for the first screens were made when the demo was built, so those are there at once. */
import { answers, kit } from 'virtual:demo'
import type { Answer } from './engine'
import type { FromWorker, ToWorker } from './worker'

export interface Status {
  stage: 'download' | 'start' | 'ready' | 'offline' | 'failed' | 'stopped'
  loaded: number // bytes
  asked: number // questions the engine still has to answer
}
let status: Status = { stage: 'download', loaded: 0, asked: 0 }
const listeners = new Set<() => void>()
const change = (patch: Partial<Status>) => {
  status = { ...status, ...patch }
  listeners.forEach((tell) => tell())
}
export const currentStatus = () => status
export const onStatus = (tell: () => void) => {
  listeners.add(tell)
  return () => listeners.delete(tell)
}

// ---- starting the engine ----

const network = window.fetch.bind(window)
const worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
const send = (message: ToWorker, give: Transferable[] = []) => worker.postMessage(message, give)
const here = (path: string) => new URL(path, document.baseURI).href

worker.onmessage = ({ data }: MessageEvent<FromWorker>) => {
  if ('id' in data) open.get(data.id)?.hear(data)
  else if (data.ready) change({ stage: 'ready' })
  else giveUp()
}
worker.onerror = () => giveUp() // the browser can't even start the worker

send({ kit: { ...kit, pyodide: here(kit.pyodide), library: here(kit.library), packages: here(kit.packages), code: here(kit.code), matches: here(kit.matches) } })
void Promise.all(kit.files.map(download)).then(
  () => status.stage === 'download' && change({ stage: 'start' }),
  () => giveUp('offline'),
)

async function download(file: string) {
  const response = await network(here(file))
  if (!response.ok) throw new Error(`${response.status} for ${file}`)
  const reader = response.body!.getReader()
  const parts: BlobPart[] = []
  for (let got = await reader.read(); !got.done; got = await reader.read()) {
    parts.push(got.value)
    change({ loaded: status.loaded + got.value.byteLength })
  }
  const bytes = await new Blob(parts).arrayBuffer()
  send({ file: here(file), bytes }, [bytes])
}

function giveUp(stage: Status['stage'] = status.stage === 'ready' ? 'stopped' : 'failed') {
  if (status.stage !== 'offline') change({ stage })
  worker.terminate()
  for (const question of open.values()) question.fail()
}

// ---- asking it something ----

const open = new Map<number, { hear: (answer: Answer) => void; fail: () => void }>()
let questions = 0
const json = (content: unknown, status = 200) => new Response(JSON.stringify(content), { status, headers: { 'Content-Type': 'application/json' } })

function ask(method: string, target: string, body: string, signal: AbortSignal): Promise<Response> {
  const known = answers[`${method} ${target} ${body}`]
  if (known) return Promise.resolve(json(known))
  return new Promise((resolve, reject) => {
    const id = ++questions
    let page!: ReadableStreamDefaultController<Uint8Array>
    const content = new ReadableStream<Uint8Array>({ start: (it) => void (page = it), cancel: () => leave() })
    let begun = false
    const begin = () => {
      if (!begun) change({ asked: status.asked - 1 })
      begun = true
    }
    const leave = () => {
      if (open.delete(id)) send({ stop: id })
    }
    open.set(id, {
      hear(answer) {
        if ('status' in answer) {
          begin()
          resolve(new Response(content, { status: answer.status, headers: { 'Content-Type': answer.type } }))
        } else if ('part' in answer) page.enqueue(answer.part)
        else {
          open.delete(id)
          page.close()
        }
      },
      fail() {
        open.delete(id)
        begin()
        const detail = 'The simulator isn’t running, so there is no answer to this. The note at the bottom of the page says what to try.'
        resolve(json({ detail }, 503))
        page.error(new Error(detail))
      },
    })
    signal.addEventListener('abort', () => {
      if (!open.has(id)) return
      leave()
      begin()
      reject(signal.reason)
      page.error(signal.reason)
    })
    change({ asked: status.asked + 1 })
    if (['offline', 'failed', 'stopped'].includes(status.stage)) open.get(id)!.fail()
    else send({ id, method, target, body })
  })
}

window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, document.baseURI)
  if (url.origin !== location.origin || !url.pathname.startsWith('/api/')) return network(input, init)
  const request = new Request(input, init)
  const body = await request.text()
  request.signal.throwIfAborted()
  return ask(request.method, url.pathname + url.search, body, request.signal)
}
