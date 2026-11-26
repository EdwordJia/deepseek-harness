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

  // 独立面板页（自包含 HTML+JS，不依赖 dsh 客户端 bundle），地址 /qa
  const panelHandler: Handler = async (_req, res) => {
    res.statusCode = 200
    res.setHeader('Content-Type', 'text/html; charset=utf-8')
    res.end(PANEL_HTML)
  }
  ctx.effect(() => ctx.webServer.register({ kind: 'prefix', path: '/qa', handler: panelHandler }), 'qa-pipeline-api: panel page')
}

const PANEL_HTML = String.raw`<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>QA 流水线</title>
<style>
body{font:13px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;background:#0f1115;color:#e6e6e6;margin:0;padding:16px}
h2{font-size:15px;margin:0 0 12px}
button{background:#22252c;color:#e6e6e6;border:1px solid #333;border-radius:6px;padding:4px 12px;cursor:pointer}
.chip{display:inline-block;padding:2px 8px;border-radius:99px;background:#22252c;margin-right:6px;font-size:12px}
table{border-collapse:collapse;width:100%;margin-top:10px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #22252c;vertical-align:middle}
th{color:#9aa}
tr.row{cursor:pointer}tr.row:hover{background:#181b22}
.g{color:#4ade80}.y{color:#fbbf24}.r{color:#f87171}
.badge{padding:2px 8px;border-radius:99px;font-size:12px}
.g .badge,.badge.g{background:rgba(74,222,128,.15)}.badge.y{background:rgba(251,191,36,.15)}.badge.r{background:rgba(248,113,113,.15)}
.bars{display:inline-flex;align-items:flex-end;gap:3px;height:20px}
.bar{width:8px;background:#4ade80;border-radius:2px 2px 0 0}
.bar.y{background:#fbbf24}.bar.r{background:#f87171}
.issues{color:#aab;padding-left:18px}
.dim{color:#778}
</style></head><body>
<h2>QA 流水线 <button id="reload">刷新</button></h2>
<div id="chips"></div>
<div id="main"></div>
<script>
const ICON={green:'🟢 正式',yellow:'🟡 复核',red:'🔴 拦截'};
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
function bars(points){
  if(!points||!points.length)return '<span class="dim">—</span>';
  const max=Math.max(1,...points.map(p=>p.blockers));
  return '<span class="bars">'+points.map(p=>{
    const h=Math.max(2,p.blockers/max*18);
    const cls=p.exit==='green'?'':p.exit==='yellow'?'y':'r';
    return '<span class="bar '+cls+'" style="height:'+h+'px" title="第'+p.round+'轮 blocker='+p.blockers+'"></span>';
  }).join('')+'</span>';
}
async function load(){
  const res=await fetch('/qa-pipeline-api/index');const data=await res.json();
  const a=data.aggregate;
  document.getElementById('chips').innerHTML=
    '<span class="chip">共 '+a.total+'</span><span class="chip g">🟢 '+a.green+'</span>'+
    '<span class="chip y">🟡 '+a.yellow+'</span><span class="chip r">🔴 '+a.red+'</span>'+
    '<span class="chip">blocker '+a.blockers+'</span><span class="chip">待复核 '+a.reviews+'</span>';
  const rows=data.cases.map(c=>{
    const cls=c.exit==='green'?'g':c.exit==='yellow'?'y':'r';
    const issues=c.non_pass&&c.non_pass.length?'<ul class="issues">'+c.non_pass.map(esc).map(t=>'<li>'+t+'</li>').join('')+'</ul>':'<span class="dim">无待确认项</span>';
    return '<tr class="row"><td>'+esc(c.case)+'</td><td><span class="badge '+cls+'">'+ICON[c.exit]+'</span></td>'+
      '<td>'+c.blockers+'</td><td>'+c.reviews+'</td><td>'+bars(c.convergence)+'</td></tr>'+
      '<tr><td colspan="5">'+issues+'</td></tr>';
  }).join('');
  document.getElementById('main').innerHTML=data.cases.length?
    '<table><thead><tr><th>案件</th><th>判定</th><th>blocker</th><th>待复核</th><th>收敛</th></tr></thead><tbody>'+rows+'</tbody></table>':
    '<p class="dim">还没有结果。先跑 run_case.py 生成数据。</p>';
}
document.getElementById('reload').onclick=load;load();
</script></body></html>`
