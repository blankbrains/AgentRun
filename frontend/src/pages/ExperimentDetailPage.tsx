import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { PassBadge, StatusBadge } from '../components/StatusBadge'
import { usePolling } from '../hooks/usePolling'
import type { ExperimentReport } from '../types'
import { failureLabel, fmtDuration, fmtNum, fmtPercent, fmtTime, isTerminal } from '../utils'

export function FailureBars({ breakdown, total }: { breakdown: Record<string, number>; total?: number }) {
  const entries = Object.entries(breakdown).sort((a, b) => b[1] - a[1])
  if (entries.length === 0) return <div className="small muted">暂无失败样本</div>
  const max = Math.max(...entries.map(([, n]) => n), 1)
  return (
    <div>
      {entries.map(([reason, count]) => (
        <div key={reason} className="bar-row">
          <span title={failureLabel(reason)}>{failureLabel(reason)}</span>
          <div className="bar-track">
            <div className="bar-fill" style={{ width: `${(count / max) * 100}%` }} />
          </div>
          <span style={{ textAlign: 'right' }}>
            {count}
            {total ? <span className="faint"> / {total}</span> : null}
          </span>
        </div>
      ))}
    </div>
  )
}

export function ExperimentDetailPage() {
  const { experimentId = '' } = useParams()
  const navigate = useNavigate()
  const [exp, setExp] = useState<ExperimentReport | null>(null)
  const [others, setOthers] = useState<ExperimentReport[]>([])
  const [compareWith, setCompareWith] = useState('')
  const [error, setError] = useState<string | null>(null)

  // Poll only the report itself; the sibling list for the compare dropdown is
  // fetched once per experiment change instead of every 2 seconds.
  const load = useCallback(async () => {
    if (!experimentId) return
    try {
      const expRes = await api.getExperiment(experimentId)
      setExp(expRes)
      setError(null)
    } catch (err: any) {
      setError(err?.message || String(err))
    }
  }, [experimentId])

  const loadSiblings = useCallback(async () => {
    try {
      const listRes = await api.listExperiments()
      const candidates = listRes.items.filter((item) => item.id !== experimentId)
      setOthers(candidates)
      setCompareWith((prev) => (prev && candidates.some((c) => c.id === prev) ? prev : candidates[0]?.id || ''))
    } catch {
      /* the compare dropdown is optional */
    }
  }, [experimentId])

  useEffect(() => {
    load()
    loadSiblings()
  }, [load, loadSiblings])

  const experimentCompleted = exp?.summary.status === 'completed'
  usePolling(load, 2000, Boolean(exp) && !experimentCompleted)

  if (error && !exp) {
    return (
      <div className="card">
        <div className="alert alert-danger">加载失败：{error}</div>
        <Link to="/experiments">← 返回实验列表</Link>
      </div>
    )
  }
  if (!exp) return <div className="card empty">加载实验报告…</div>

  const s = exp.summary
  const items = exp.items || []
  const judgeColor = (v: number) => (v >= 4 ? '#16a37b' : v >= 2.5 ? '#d18b1f' : '#dc5a4f')

  return (
    <div>
      <div style={{ marginBottom: 10 }}>
        <Link to="/experiments">← 返回实验列表</Link>
      </div>
      <div className="page-header">
        <div>
          <h1 className="page-title">{exp.name}</h1>
          <p className="page-subtitle">
            {exp.provider}/{exp.model} · 创建于 {fmtTime(exp.created_at)} · 配置：
            <span className="mono" style={{ marginLeft: 4 }}>
              strategy={exp.config?.context?.strategy} · max_steps={exp.config?.limits?.max_steps} · judge=
              {exp.config?.evaluation?.judge?.enabled ? 'on' : 'off'}
            </span>
          </p>
        </div>
        <div className="actions-row">
          {others.length > 0 && (
            <>
              <select value={compareWith} onChange={(e) => setCompareWith(e.target.value)} style={{ width: 240 }}>
                {others.map((o) => (
                  <option key={o.id} value={o.id}>
                    对比：{o.name}
                  </option>
                ))}
              </select>
              <button
                className="btn btn-primary"
                onClick={() => navigate(`/compare?a=${exp.id}&b=${compareWith}`)}
                disabled={!compareWith}
              >
                实验对比
              </button>
            </>
          )}
        </div>
      </div>

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">通过率</div>
          <div className="stat-value">{fmtPercent(s.pass_rate)}</div>
          <div className="stat-hint">
            {s.passed} / {s.total} 题通过（隐藏单测全部通过）
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">执行进度</div>
          <div className="stat-value">
            {s.completed} <span style={{ fontSize: 15, color: 'var(--text-3)' }}>/ {s.total}</span>
          </div>
          <div className="progress" style={{ marginTop: 6 }}>
            <div className={`progress-bar ${s.status === 'completed' ? 'success' : ''}`} style={{ width: `${s.progress * 100}%` }} />
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">平均 Token</div>
          <div className="stat-value">{fmtNum(Math.round(s.avg_tokens))}</div>
          <div className="stat-hint">累计 {fmtNum(s.total_tokens)}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">平均耗时</div>
          <div className="stat-value">{fmtDuration(s.avg_duration_ms)}</div>
          <div className="stat-hint">端到端执行</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">LLM Judge 均分</div>
          <div className="stat-value">{s.avg_judge_score !== null ? s.avg_judge_score.toFixed(2) : '—'}</div>
          <div className="stat-hint">{s.judged ? `已评估 ${s.judged} 题` : '未开启 Judge'}</div>
        </div>
      </div>

      <div className="two-col">
        <div className="card">
          <div className="card-title">
            <span>任务明细</span>
            <span className="card-subtitle">{s.completed < s.total ? '执行中，自动刷新…' : '点击题目查看完整执行轨迹'}</span>
          </div>
          {items.length === 0 ? (
            <div className="empty">暂无任务</div>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>任务</th>
                    <th>运行状态</th>
                    <th>单测</th>
                    <th>Token</th>
                    <th>耗时</th>
                    <th>失败原因</th>
                    <th>Judge</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr
                      key={item.task_id}
                      className="clickable"
                      tabIndex={0}
                      role="link"
                      onClick={() => navigate(`/runs/${item.run_id}`)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          navigate(`/runs/${item.run_id}`)
                        }
                      }}
                    >
                      <td>
                        <div style={{ fontWeight: 550 }}>{item.task_id}</div>
                        <div className="small faint">{item.task_title}</div>
                      </td>
                      <td>
                        <StatusBadge status={item.status} />
                      </td>
                      <td>
                        <PassBadge run={{ status: item.status, verification_passed: item.verification_passed, failure_reason: item.failure_reason }} />
                      </td>
                      <td>{fmtNum(item.total_tokens)}</td>
                      <td>{fmtDuration(item.duration_ms)}</td>
                      <td className="small muted">
                        {item.failure_reason ? failureLabel(item.failure_reason) : isTerminal(item.status) ? '—' : '执行中'}
                      </td>
                      <td>
                        {item.judge_score !== null ? (
                          <span style={{ fontWeight: 600, color: judgeColor(item.judge_score) }}>{item.judge_score.toFixed(1)}</span>
                        ) : (
                          <span className="faint">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <div>
          <div className="card">
            <div className="card-title">
              <span>失败原因分布</span>
              <span className="card-subtitle">分层评估 · 失败归因</span>
            </div>
            <FailureBars breakdown={s.failure_breakdown} total={s.total} />
          </div>
          <div className="card">
            <div className="card-title">实验配置</div>
            <pre className="pre pre-light">{JSON.stringify(exp.config, null, 2)}</pre>
          </div>
        </div>
      </div>
    </div>
  )
}
