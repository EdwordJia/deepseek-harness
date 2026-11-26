/**
 * QA 流水线面板：案件表 + 三色判定 + blocker 递减收敛。
 * 数据来自 Host 插件注册的 `/qa-pipeline-api/index`（读取流水线判定结果并聚合）。
 */
import { useCallback, useEffect, useState } from 'react'
import css from './QaPipelinePanel.module.css'

export type QaExit = 'green' | 'yellow' | 'red'

export interface QaConvergencePoint {
  round: number
  blockers: number
  exit: string
}

export interface QaCase {
  case: string
  exit: QaExit
  blockers: number
  reviews: number
  masked?: { phone?: string; id_number?: string }
  forced_reason?: string
  non_pass: string[]
  dispatch_dir: string
  convergence: QaConvergencePoint[]
}

export interface QaIndex {
  generated_at: string
  aggregate: { total: number; green: number; yellow: number; red: number; blockers: number; reviews: number }
  cases: QaCase[]
}

const EXIT_LABEL: Record<QaExit, string> = { green: '🟢 正式', yellow: '🟡 复核', red: '🔴 拦截' }
const ENDPOINT = '/qa-pipeline-api/index'

function Convergence({ points }: { points: QaConvergencePoint[] }) {
  if (!points.length) return <span className={css.dim}>—</span>
  const max = Math.max(1, ...points.map(p => p.blockers))
  return (
    <span className={css.convergence} title={points.map(p => `第${p.round}轮 blocker=${p.blockers}`).join(' / ')}>
      {points.map(p => (
        <span key={p.round} className={css.barSlot}>
          <span
            className={css.bar}
            data-exit={p.exit}
            style={{ height: `${Math.max(2, (p.blockers / max) * 18)}px` }}
          />
          <span className={css.round}>{p.round}</span>
        </span>
      ))}
    </span>
  )
}

export function QaPipelinePanel() {
  const [data, setData] = useState<QaIndex | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [expanded, setExpanded] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const response = await fetch(ENDPOINT, { headers: { Accept: 'application/json' } })
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
      setData((await response.json()) as QaIndex)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  const aggregate = data?.aggregate
  return (
    <div className={css.panel}>
      <header className={css.header}>
        <div className={css.titleRow}>
          <span className={css.title}>QA 流水线</span>
          <button type="button" className={css.reload} onClick={() => void load()} disabled={loading}>
            {loading ? '加载中…' : '刷新'}
          </button>
        </div>
        {aggregate ? (
          <div className={css.chips}>
            <span className={css.chip}>共 {aggregate.total}</span>
            <span className={css.chip} data-exit="green">🟢 {aggregate.green}</span>
            <span className={css.chip} data-exit="yellow">🟡 {aggregate.yellow}</span>
            <span className={css.chip} data-exit="red">🔴 {aggregate.red}</span>
            <span className={css.chip}>blocker {aggregate.blockers}</span>
            <span className={css.chip}>待复核 {aggregate.reviews}</span>
          </div>
        ) : null}
      </header>

      {error ? <div className={css.error}>读取失败：{error}</div> : null}
      {!data && !error && loading ? <div className={css.empty}>加载中…</div> : null}
      {data && data.cases.length === 0 ? (
        <div className={css.empty}>
          还没有结果。先跑流水线（归置 → 抽取 → 裁判 → 分流），例如
          <code> run_case.py &lt;zip或案件目录&gt; --out &lt;目录&gt;</code>，再把结果目录配到本插件。
        </div>
      ) : null}

      {data && data.cases.length > 0 ? (
        <table className={css.table}>
          <thead>
            <tr>
              <th>案件</th><th>判定</th><th>blocker</th><th>待复核</th><th>收敛</th>
            </tr>
          </thead>
          <tbody>
            {data.cases.map(item => (
              <Row
                key={item.case}
                item={item}
                expanded={expanded === item.case}
                onToggle={() => { setExpanded(expanded === item.case ? null : item.case) }}
              />
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  )
}

function Row({ item, expanded, onToggle }: { item: QaCase; expanded: boolean; onToggle: () => void }) {
  return (
    <>
      <tr className={css.row} data-exit={item.exit} onClick={onToggle}>
        <td className={css.caseName} title={item.dispatch_dir}>
          <span className={css.caret}>{expanded ? '▾' : '▸'}</span>
          {item.case}
        </td>
        <td><span className={css.badge} data-exit={item.exit}>{EXIT_LABEL[item.exit]}</span></td>
        <td className={css.num}>{item.blockers}</td>
        <td className={css.num}>{item.reviews}</td>
        <td><Convergence points={item.convergence} /></td>
      </tr>
      {expanded ? (
        <tr className={css.detailRow}>
          <td colSpan={5}>
            {item.forced_reason ? <div className={css.forced}>⚠ {item.forced_reason}</div> : null}
            {item.non_pass.length ? (
              <ul className={css.issues}>
                {item.non_pass.map(text => <li key={text}>{text}</li>)}
              </ul>
            ) : <div className={css.dim}>无待确认项</div>}
            {item.masked?.phone || item.masked?.id_number ? (
              <div className={css.masked}>
                脱敏：{item.masked.phone ?? '—'} / {item.masked.id_number ?? '—'}
              </div>
            ) : null}
          </td>
        </tr>
      ) : null}
    </>
  )
}
