import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import type { ExperimentCompareResponse } from '../types'
import { failureLabel, fmtDuration, fmtNum, fmtPctValue, fmtPercent } from '../utils'
import { FailureBars } from './ExperimentDetailPage'

export function ComparePage() {
  const [params] = useSearchParams()
  const a = params.get('a') || ''
  const b = params.get('b') || ''
  const [data, setData] = useState<ExperimentCompareResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!a || !b) {
      setError('缺少对比实验参数，请从实验详情页选择两个实验进行对比。')
      return
    }
    api
      .compareExperiments(a, b)
      .then(setData)
      .catch((err: any) => setError(err?.message || String(err)))
  }, [a, b])

  if (error) {
    return (
      <div className="card">
        <div className="alert alert-danger">{error}</div>
        <Link to="/experiments">← 返回实验列表</Link>
      </div>
    )
  }
  if (!data) return <div className="card empty">正在对比…</div>

  const { delta } = data
  const sa = data.a.summary
  const sb = data.b.summary
  const passDeltaPts = delta.pass_rate_delta !== null ? delta.pass_rate_delta * 100 : null
  const improved = delta.pass_rate_delta !== null && delta.pass_rate_delta > 0
  const regressed = delta.pass_rate_delta !== null && delta.pass_rate_delta < 0

  return (
    <div>
      <div style={{ marginBottom: 10 }}>
        <Link to={`/experiments/${a}`}>← 返回实验 A</Link>
      </div>
      <div className="page-header">
        <div>
          <h1 className="page-title">实验对比</h1>
          <p className="page-subtitle">
            A：{data.a.name}　vs　B：{data.b.name}（变化量 = B − A）
          </p>
        </div>
      </div>

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">通过率变化</div>
          <div className="stat-value" style={{ color: improved ? 'var(--success)' : regressed ? 'var(--danger)' : undefined }}>
            {passDeltaPts === null ? '—' : `${passDeltaPts > 0 ? '+' : ''}${passDeltaPts.toFixed(1)} pp`}
          </div>
          <div className="stat-hint">
            A {fmtPercent(sa.pass_rate)} → B {fmtPercent(sb.pass_rate)}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">平均 Token 变化</div>
          <div className="stat-value">
            {delta.avg_tokens_delta > 0 ? '+' : ''}
            {fmtNum(Math.round(delta.avg_tokens_delta))}
          </div>
          <div className="stat-hint">
            {delta.avg_tokens_delta_pct !== null ? `${fmtPctValue(delta.avg_tokens_delta_pct)} · ` : ''}
            A {fmtNum(Math.round(sa.avg_tokens))} → B {fmtNum(Math.round(sb.avg_tokens))}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">平均耗时变化</div>
          <div className="stat-value" style={{ fontSize: 19 }}>
            {delta.avg_duration_ms_delta > 0 ? '+' : ''}
            {fmtDuration(Math.abs(delta.avg_duration_ms_delta))}
          </div>
          <div className="stat-hint">
            A {fmtDuration(sa.avg_duration_ms)} → B {fmtDuration(sb.avg_duration_ms)}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Judge 均分变化</div>
          <div className="stat-value">
            {delta.avg_judge_score_delta === null
              ? '—'
              : `${delta.avg_judge_score_delta > 0 ? '+' : ''}${delta.avg_judge_score_delta.toFixed(2)}`}
          </div>
          <div className="stat-hint">
            A {sa.avg_judge_score !== null ? sa.avg_judge_score.toFixed(2) : '—'} → B{' '}
            {sb.avg_judge_score !== null ? sb.avg_judge_score.toFixed(2) : '—'}
          </div>
        </div>
      </div>

      <div className="compare-grid">
        {[
          { label: 'A', exp: data.a, s: sa },
          { label: 'B', exp: data.b, s: sb },
        ].map(({ label, exp, s }) => (
          <div className="card" key={label}>
            <div className="card-title">
              <span>
                {label} · {exp.name}
              </span>
              <Link to={`/experiments/${exp.id}`} className="small">
                查看详情
              </Link>
            </div>
            <div className="kv-grid">
              <div>
                <div className="kv-label">通过率</div>
                <div className="kv-value">{fmtPercent(s.pass_rate)}（{s.passed}/{s.total}）</div>
              </div>
              <div>
                <div className="kv-label">平均 Token</div>
                <div className="kv-value">{fmtNum(Math.round(s.avg_tokens))}</div>
              </div>
              <div>
                <div className="kv-label">平均耗时</div>
                <div className="kv-value">{fmtDuration(s.avg_duration_ms)}</div>
              </div>
              <div>
                <div className="kv-label">Provider / 模型</div>
                <div className="kv-value">
                  {exp.provider} / {exp.model}
                </div>
              </div>
            </div>
            <div style={{ marginTop: 10 }}>
              <div className="small muted" style={{ marginBottom: 5 }}>
                通过率
              </div>
              <div className="progress">
                <div className="progress-bar success" style={{ width: `${s.pass_rate * 100}%` }} />
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="two-col section-gap">
        <div className="card">
          <div className="card-title">逐题对比</div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>任务</th>
                  <th>A 结果</th>
                  <th>B 结果</th>
                  <th>Token（A → B）</th>
                  <th>变化</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((row) => {
                  const ia = row.a
                  const ib = row.b
                  const tokenDelta = (ib?.total_tokens ?? 0) - (ia?.total_tokens ?? 0)
                  const bothPass = ia?.passed && ib?.passed
                  const bothFail = !ia?.passed && !ib?.passed
                  return (
                    <tr key={row.task_id}>
                      <td>
                        <div style={{ fontWeight: 550 }}>{row.task_id}</div>
                        <div className="small faint">{row.task_title}</div>
                      </td>
                      <td>
                        {ia ? (
                          <Link to={`/runs/${ia.run_id}`} className="small">
                            {ia.passed ? '通过' : `未通过 · ${failureLabel(ia.failure_reason)}`}
                          </Link>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td>
                        {ib ? (
                          <Link to={`/runs/${ib.run_id}`} className="small">
                            {ib.passed ? '通过' : `未通过 · ${failureLabel(ib.failure_reason)}`}
                          </Link>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="small">
                        {fmtNum(ia?.total_tokens ?? 0)} → {fmtNum(ib?.total_tokens ?? 0)}
                      </td>
                      <td>
                        {bothPass || bothFail ? (
                          <span className="badge badge-muted badge-plain">持平</span>
                        ) : ib?.passed ? (
                          <span className="badge badge-success badge-plain">B 修复 +1</span>
                        ) : (
                          <span className="badge badge-danger badge-plain">B 退化 −1</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
        <div>
          <div className="card">
            <div className="card-title">A · 失败原因</div>
            <FailureBars breakdown={sa.failure_breakdown} total={sa.total} />
          </div>
          <div className="card">
            <div className="card-title">B · 失败原因</div>
            <FailureBars breakdown={sb.failure_breakdown} total={sb.total} />
          </div>
        </div>
      </div>
    </div>
  )
}
