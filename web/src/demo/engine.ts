/** Starts the Python engine without a server. The demo's worker uses it in the browser and `scripts/build-demo.ts` in
 *  Node, so what the build has tried out is what runs in the browser later. */
import type { loadPyodide, PyodideConfig } from 'pyodide'

/** What the build puts next to the app, for the browser to download. */
export interface Kit {
  pyodide: string // the folder with Pyodide itself
  library: string // Python's standard library
  packages: string // numpy, FastAPI and what they need
  code: string // the fearless package as JSON: path -> source
  league: string // the made-up league, gzipped
  release: unknown // which Python this is. Pyodide wants to know before it starts
  files: string[] // everything to download, except the two scripts that Pyodide imports by itself
  bytes: number // what that adds up to
  slow: string[] // the kinds of questions that take a simulation, the most important first
}

export interface Question {
  id: number
  method: string
  target: string
  body: string
}
export type Answer =
  | { id: number; status: number; type: string }
  | { id: number; part: Uint8Array; more: boolean }
  | { id: number; done: true }

interface Bridge {
  load(): void
  answer(
    method: string, target: string, body: string, begin: (status: number, type: string) => void,
    part: (bytes: { toJs(): Uint8Array }, more: boolean) => void, gone: Promise<void>, pause?: () => Promise<void>,
  ): Promise<void>
}

interface Parts { packages: Uint8Array[]; code: Record<string, string>; league?: Uint8Array }

/** Without a league, it makes one up. */
export async function start(load: typeof loadPyodide, config: PyodideConfig, parts: Parts) {
  const python = await load({ ...config, packages: [], env: { FEARLESS_DEMO: '1', PYTHONPATH: '/app:/app/src', PYTHONDONTWRITEBYTECODE: '1' } })
  const extractDir: string = python.runPython('import site; site.getsitepackages()[0]')
  for (const archive of parts.packages) python.unpackArchive(archive, 'zip', { extractDir })
  python.FS.mkdirTree('/app/data')
  python.FS.mkdirTree('/app/src/fearless')
  for (const [path, text] of Object.entries(parts.code)) python.FS.writeFile(`/app/${path}`, text)
  if (parts.league) python.FS.writeFile('/app/data/demo.sqlite', parts.league)
  python.pyimport('importlib').invalidate_caches() // Python looked for these folders when it started, before they were there

  const bridge = python.pyimport('bridge') as unknown as Bridge
  if (!parts.league) python.pyimport('fearless.demo').build()
  bridge.load()
  return {
    python,
    /** `tell` gets the answer in parts: the status, then the body, then that it's done. For the rest, see bridge.py. */
    ask: async ({ id, method, target, body }: Question, tell: (answer: Answer) => void, gone: Promise<void> = new Promise(() => {}), pause?: () => Promise<void>) => {
      await bridge.answer(method, target, body, (status, type) => tell({ id, status, type }), (bytes, more) => tell({ id, part: bytes.toJs(), more }), gone, pause)
      tell({ id, done: true })
    },
  }
}
