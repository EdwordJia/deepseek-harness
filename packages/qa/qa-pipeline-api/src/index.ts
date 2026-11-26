/**
 * Node plugin: serves `/qa-pipeline-api/index` for the browser QA panel.
 *
 * Aggregates pipeline verdicts from the configured data directory. Layout:
 *   <dataDir>/qa_index.json                 (preferred, produced by qa_index.py)
 *   <dataDir>/dispatch/{delivered,review,blocked}/*.verdict.json  (fallback scan)
 *
 * @module @deepseek-ai/dsh-qa-pipeline-api
 */
import { readFile, readdir } from 'node:fs/promises'
import { join } from 'node:path'

export const inject = ['webServer']

const PREFIX = '/qa-pipeline-api'

export interface QaPluginConfig {
  /** Directory holding pipeline results (defaults to `<cwd>/.qa-pipeline`). */
  dataDir?: string
}

interface VerdictGate {
  gate?: string
  name?: string
  status?: string
  reason?: string
}

interface VerdictFile {
  case?: string
  exit?: string
  blockers?: number
  reviews?: number
  masked?: Record<string, string>
  forced_reason?: string
  gates?: VerdictGate[]
}

async function readJson(path: string): Promise<unknown> {
  try {
    return JSON.parse(await readFile(path, 'utf8'))
  } catch {
    return null
  }
}

function summarize(cases: Array<Record<string, unknown>>) {
  const aggregate = {
    total: cases.length,
    green: cases.filter(c => c.exit === 'green').length,
    yellow: cases.filter(c => c.exit === 'yellow').length,
    red: cases.filter(c => c.exit === 'red').length,
    blockers: cases.reduce((sum, c) => sum + Number(c.blockers ?? 0), 0),
    reviews: cases.reduce((sum, c) => sum + Number(c.reviews ?? 0), 0),
  }
  return { generated_at: new Date().toISOString(), aggregate, cases }
}

async function scanDispatch(dispatchDir: string): Promise<Array<Record<string, unknown>>> {
  let groups
  try {
    groups = await readdir(dispatchDir, { withFileTypes: true })
  } catch {
    return []
  }
  const cases: Array<Record<string, unknown>> = []
  for (const group of groups) {
    if (!group.isDirectory()) continue
    const groupDir = join(dispatchDir, group.name)
    let files: string[]
    try {
      files = await readdir(groupDir)
    } catch {
      continue
    }
    for (const file of files) {
      if (!file.endsWith('.verdict.json')) continue
      const verdict = (await readJson(join(groupDir, file))) as VerdictFile | null
      if (!verdict || typeof verdict !== 'object') continue
      const gates = Array.isArray(verdict.gates) ? verdict.gates : []
      cases.push({
        case: verdict.case ?? file.replace(/\.verdict\.json$/, ''),
        exit: verdict.exit ?? 'red',
        blockers: verdict.blockers ?? 0,
        reviews: verdict.reviews ?? 0,
        masked: verdict.masked ?? {},
        forced_reason: verdict.forced_reason,
        non_pass: gates.filter(g => g.status !== 'pass')
          .map(g => `${g.gate ?? ''} ${g.name ?? ''}: ${g.reason ?? ''}`.trim()),
        dispatch_dir: groupDir,
        convergence: [],
      })
    }
  }
  return cases
}

async function aggregate(dataDir: string) {
  const index = (await readJson(join(dataDir, 'qa_index.json'))) as
    { cases?: Array<Record<string, unknown>> } | null
  if (index && Array.isArray(index.cases)) return index
  return summarize(await scanDispatch(join(dataDir, 'dispatch')))
}

type Handler = (req: import('node:http').IncomingMessage, res: import('node:http').ServerResponse, url?: URL) => Promise<void>

export function apply(ctx: {
  effect: (fn: () => () => void, label?: string) => void
  webServer: { register: (entry: { kind: 'prefix'; path: string; handler: Handler }) => () => void }
}, config: QaPluginConfig = {}): void {
  const dataDir = (config.dataDir || join(process.cwd(), '.qa-pipeline')).replace(/\/$/, '')
  const handler: Handler = async (req, res, url) => {
    // webserver 不同版本对 handler 的调用签名不一（(req,res) 或 (req,res,url)），统一从 req.url 取路径
    const pathname = url ? url.pathname : new URL(req.url ?? '/', 'http://x').pathname
    if (!pathname.startsWith(`${PREFIX}/index`)) {
      res.statusCode = 404
      res.end('not found')
      return
    }
    try {
      res.statusCode = 200
      res.setHeader('Content-Type', 'application/json; charset=utf-8')
      res.setHeader('Cache-Control', 'no-store')
      res.end(JSON.stringify(await aggregate(dataDir)))
    } catch (error) {
      res.statusCode = 500
      res.setHeader('Content-Type', 'application/json; charset=utf-8')
      res.end(JSON.stringify({ error: error instanceof Error ? error.message : String(error) }))
    }
  }
  ctx.effect(() => ctx.webServer.register({ kind: 'prefix', path: PREFIX, handler }), 'qa-pipeline-api: routes')
}
