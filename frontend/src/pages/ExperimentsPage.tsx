import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, PROJECT_CHANGED_EVENT } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { ExperimentReport, ProviderInfo } from '../types'
import { fmtDuration, fmtNum, fmtPercent, fmtTime, parseJsonSafe } from '../utils'

export function ExperimentsPage() {
  const navigate = useNavigate()
  const [experiments, setExperiments] = useState<ExperimentReport[]>([])
  const [providers, setProviders] = useState<ProviderInfo[]>([])
  const [name, setName] = useState('')
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [limit, setLimit] = useState('5')
  const [judgeEnabled, setJudgeEnabled] = useState(false)
  const [configText, setConfigText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [projectTick, setProjectTick] = useState(0)
  const [compareSelection, setCompareSelection] = useState<string[]>([])

  const toggleCompare = (id: string) => {
    setCompareSelection((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id)
      if (prev.length >= 2) return [prev[1], id]
      return [...prev, id]
    })
  }

  const openCompare = () => {
    if (compareSelection.length === 2) {
      navigate(`/compare?a=${compareSelection[0]}&b=${compareSelection[1]}`)
    }
  }

  useEffect(() => {
    const onProject = () => setProjectTick((n) => n + 1)
    window.addEventListener(PROJECT_CHANGED_EVENT, onProject)
    return () => window.removeEventListener(PROJECT_CHANGED_EVENT, onProject)
  }, [])

  const load = useCallback(async () => {
    try {
      const [expsRes, providersRes] = await Promise.all([api.listExperiments(), api.providers()])
      setExperiments(expsRes.items)
      setProviders(providersRes.items)
      setProvider((prev) => prev || providersRes.default)
    } catch (err: any) {
      setError(err?.message || String(err))
    }
  }, [projectTick])

  useEffect(() => {
    load()
  }, [load])

  usePolling(load, 3000)

  const submit = async () => {
    if (!name.trim()) {
      setError('请填写实验名称')
      return
    }
    const parsed = parseJsonSafe(configText)
    if (!parsed.ok) {
      setError(parsed.error || '高级配置 JSON 无效')
      return
    }
    setCreating(true)
    setError(null)
    setNotice(null)
    try {
      const report = await api.createExperiment({
        name: name.trim(),
        provider: provider || undefined,
        model: model.trim() || undefined,
        limit: Math.max(0, Math.min(100, Number(limit) || 0)),
        judge_enabled: judgeEnabled,
        config: parsed.value,
      })
      setNotice(`实验已创建，共提交 ${report.summary.total} 个任务。`)
      setName('')
      load()
      navigate(`/experiments/${report.id}`)
    } catch (err: any) {
      setError(err?.message || String(err))
    } finally {
      setCreating(false)
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">对照实验与分层评估</h1>
          <p className="page-subtitle">
            批量执行 benchmark 任务，按单测确定性校验 + 独立 LLM Judge 汇总通过率、Token 成本与失败原因
          </p>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      <div className="card">
        <div className="card-title">
          <span>新建对照实验</span>
          <span className="card-subtitle">例如 baseline 使用 naive 上下文策略，treatment 使用 optimized</span>
        </div>
        <div className="form-grid-2">
          <div className="form-row">
            <label>实验名称</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：naive 上下文基线（前 10 题）"
            />
          </div>
          <div className="form-row">
            <label>Provider</label>
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              {providers.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.display_name} ({p.model}){p.api_key_configured ? '' : ' · 未配置 Key'}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="form-grid-2">
          <div className="form-row">
            <label>任务数量（0 表示全部任务）</label>
            <input type="number" min={0} max={100} value={limit} onChange={(e) => setLimit(e.target.value)} />
          </div>
          <div className="form-row">
            <label>模型覆盖（可选）</label>
            <input type="text" value={model} onChange={(e) => setModel(e.target.value)} placeholder="使用 Provider 默认模型" />
          </div>
        </div>
        <div className="form-row">
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 400, color: 'var(--text)' }}>
            <input type="checkbox" checked={judgeEnabled} onChange={(e) => setJudgeEnabled(e.target.checked)} style={{ width: 'auto' }} />
            每个任务完成后额外调用 LLM Judge 评分（独立评估层）
          </label>
        </div>
        <div className="form-row">
          <label>高级运行配置（JSON，可选，作用于本实验所有运行）</label>
          <textarea
            rows={3}
            value={configText}
            onChange={(e) => setConfigText(e.target.value)}
            placeholder={`例如：{"context": {"strategy": "naive"}} 或 {"context": {"keep_recent_rounds": 2}, "limits": {"max_steps": 10}}`}
          />
        </div>
        <div className="actions-row">
          <button className="btn btn-primary" onClick={submit} disabled={creating}>
            {creating ? '提交中…' : '创建并运行实验'}
          </button>
          <span className="small faint">任务会通过 Kafka 批量派发，由 Worker 并发控速执行。</span>
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          <span>实验列表</span>
          <span className="card-subtitle">每 3 秒自动刷新进度；勾选两个实验可直接对比</span>
        </div>
        {experiments.length > 0 && (
          <div className="form-inline" style={{ marginBottom: 10 }}>
            <button className="btn btn-small btn-primary" disabled={compareSelection.length !== 2} onClick={openCompare}>
              对比所选实验（{compareSelection.length}/2）
            </button>
            {compareSelection.length > 0 && (
              <button className="btn btn-small" onClick={() => setCompareSelection([])}>
                清空选择
              </button>
            )}
            {compareSelection.length === 2 && (
              <span className="small muted">
                A：{experiments.find((e) => e.id === compareSelection[0])?.name || compareSelection[0].slice(0, 8)}　vs　B：
                {experiments.find((e) => e.id === compareSelection[1])?.name || compareSelection[1].slice(0, 8)}
              </span>
            )}
          </div>
        )}
        {experiments.length === 0 ? (
          <div className="empty">暂无实验，先创建一个对照实验吧。</div>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>对比</th>
                  <th>实验</th>
                  <th>Provider / 模型</th>
                  <th>进度</th>
                  <th>通过率</th>
                  <th>平均 Token</th>
                  <th>平均耗时</th>
                  <th>Judge</th>
                  <th>创建时间</th>
                </tr>
              </thead>
              <tbody>
                {experiments.map((exp) => {
                  const s = exp.summary
                  const selected = compareSelection.includes(exp.id)
                  return (
                    <tr
                      key={exp.id}
                      className="clickable"
                      tabIndex={0}
                      role="link"
                      onClick={() => navigate(`/experiments/${exp.id}`)}
                      onKeyDown={(e) => {
                        if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
                          e.preventDefault()
                          navigate(`/experiments/${exp.id}`)
                        }
                      }}
                    >
                      <td onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={selected}
                          onChange={() => toggleCompare(exp.id)}
                          onClick={(e) => e.stopPropagation()}
                          aria-label={`选择 ${exp.name} 参与对比`}
                          style={{ width: 'auto' }}
                        />
                      </td>
                      <td>
                        <div style={{ fontWeight: 550 }}>{exp.name}</div>
                        <div className="small faint mono">{exp.id.slice(0, 8)}</div>
                      </td>
                      <td>
                        <div>{exp.provider}</div>
                        <div className="small faint">{exp.model}</div>
                      </td>
                      <td style={{ minWidth: 130 }}>
                        <div className="progress">
                          <div
                            className={`progress-bar ${s.status === 'completed' ? 'success' : ''}`}
                            style={{ width: `${s.progress * 100}%` }}
                          />
                        </div>
                        <div className="small faint" style={{ marginTop: 3 }}>
                          {s.completed}/{s.total} 已完成
                        </div>
                      </td>
                      <td>
                        <strong>{fmtPercent(s.pass_rate)}</strong>
                        <div className="small faint">
                          {s.passed}/{s.total} 通过
                        </div>
                      </td>
                      <td>{fmtNum(Math.round(s.avg_tokens))}</td>
                      <td>{fmtDuration(s.avg_duration_ms)}</td>
                      <td>{s.avg_judge_score !== null ? s.avg_judge_score.toFixed(2) : '—'}</td>
                      <td className="small muted">{fmtTime(exp.created_at)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
