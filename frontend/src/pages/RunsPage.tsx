import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, PROJECT_CHANGED_EVENT } from '../api'
import { RunTrendBars, StatusDonut } from '../components/MiniCharts'
import { PassBadge, StatusBadge } from '../components/StatusBadge'
import { RunCreateModal } from '../components/RunCreateModal'
import { usePolling } from '../hooks/usePolling'
import type { BenchmarkTask, HarnessProfileInfo, MetaInfo, OverviewStats, ProviderInfo, RunSummary } from '../types'
import { fmtDuration, fmtNum, fmtPercent, fmtTime, failureLabel } from '../utils'

const PAGE_SIZE = 20

const STATUS_TABS = [
  { key: '', label: '全部' },
  { key: 'running', label: '执行中' },
  { key: 'waiting_approval', label: '等待审批' },
  { key: 'queued', label: '排队中' },
  { key: 'succeeded', label: '成功' },
  { key: 'failed', label: '失败' },
  { key: 'cancelled', label: '已取消' },
]

export function RunsPage() {
  const navigate = useNavigate()
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [trendRuns, setTrendRuns] = useState<RunSummary[]>([])
  const [total, setTotal] = useState(0)
  const [stats, setStats] = useState<OverviewStats | null>(null)
  const [tasks, setTasks] = useState<BenchmarkTask[]>([])
  const [providers, setProviders] = useState<ProviderInfo[]>([])
  const [profiles, setProfiles] = useState<HarnessProfileInfo[]>([])
  const [meta, setMeta] = useState<MetaInfo | null>(null)
  const [status, setStatus] = useState('')
  const [providerFilter, setProviderFilter] = useState('')
  const [search, setSearch] = useState('')
  const [appliedSearch, setAppliedSearch] = useState('')
  const [page, setPage] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const [projectTick, setProjectTick] = useState(0)

  useEffect(() => {
    const onProject = () => setProjectTick((n) => n + 1)
    window.addEventListener(PROJECT_CHANGED_EVENT, onProject)
    return () => window.removeEventListener(PROJECT_CHANGED_EVENT, onProject)
  }, [])

  const loadRuns = useCallback(async () => {
    try {
      const [listRes, trendRes, statsRes] = await Promise.all([
        api.listRuns({
          status: status || undefined,
          provider: providerFilter || undefined,
          q: appliedSearch || undefined,
          limit: PAGE_SIZE,
          offset: page * PAGE_SIZE,
        }),
        api.listRuns({ limit: 200 }),
        api.overview(),
      ])
      setRuns(listRes.items)
      setTrendRuns(trendRes.items)
      setTotal(listRes.total)
      setStats(statsRes)
      setError(null)
    } catch (err: any) {
      setError(err?.message || String(err))
    } finally {
      setLoading(false)
    }
  }, [status, providerFilter, appliedSearch, page, projectTick])

  useEffect(() => {
    api.benchmarkTasks().then((res) => setTasks(res.items)).catch(() => undefined)
    api.providers().then((res) => setProviders(res.items)).catch(() => undefined)
    api.harnessProfiles().then((res) => setProfiles(res.profiles)).catch(() => undefined)
    api.meta().then(setMeta).catch(() => undefined)
  }, [])

  useEffect(() => {
    loadRuns()
  }, [loadRuns])

  usePolling(loadRuns, 3000)

  const byStatus = useMemo(() => stats?.by_status || {}, [stats])
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const applyFilters = (next: { status?: string; provider?: string }) => {
    if (next.status !== undefined) setStatus(next.status)
    if (next.provider !== undefined) setProviderFilter(next.provider)
    setPage(0)
  }

  const submitSearch = () => {
    setAppliedSearch(search.trim())
    setPage(0)
  }

  const tabCount = (key: string): number => {
    if (!stats) return 0
    if (key === '') return stats.total_runs
    return byStatus[key] || 0
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">任务总览</h1>
          <p className="page-subtitle">异步执行引擎的实时任务队列、执行结果与成本视图</p>
        </div>
        <button className="btn btn-primary" onClick={() => setModalOpen(true)} disabled={tasks.length === 0}>
          + 新建排障任务
        </button>
      </div>

      {error && <div className="alert alert-danger">加载失败：{error}</div>}

      <div className="stats-grid">
        <div className="stat-card accent-blue">
          <div className="stat-label">任务总数</div>
          <div className="stat-value">{fmtNum(stats?.total_runs ?? 0)}</div>
          <div className="stat-hint">累计提交的运行</div>
        </div>
        <div className="stat-card accent-amber">
          <div className="stat-label">执行中 / 排队</div>
          <div className="stat-value">
            {fmtNum(stats?.running ?? 0)} <span style={{ color: 'var(--text-3)', fontSize: 15 }}>/ {fmtNum(stats?.queued ?? 0)}</span>
          </div>
          <div className="stat-hint">Kafka 消费池并发控速</div>
        </div>
        <div className="stat-card accent-green">
          <div className="stat-label">单测通过率</div>
          <div className="stat-value">{fmtPercent(stats?.pass_rate ?? 0)}</div>
          <div className="stat-hint">
            通过 {fmtNum(stats?.passed ?? 0)} · 成功 {fmtNum(stats?.succeeded ?? 0)} · 失败 {fmtNum(stats?.failed ?? 0)}
          </div>
        </div>
        <div className="stat-card accent-purple">
          <div className="stat-label">平均 Token / 任务</div>
          <div className="stat-value">{fmtNum(Math.round(stats?.avg_tokens ?? 0))}</div>
          <div className="stat-hint">累计 {fmtNum(stats?.total_tokens ?? 0)} tokens</div>
        </div>
        <div className="stat-card accent-slate">
          <div className="stat-label">平均耗时</div>
          <div className="stat-value">{fmtDuration(stats?.avg_duration_ms ?? 0)}</div>
          <div className="stat-hint">端到端引擎执行时间</div>
        </div>
      </div>

      <div className="insight-row">
        <div className="card chart-card">
          <div className="card-title">
            <span>状态分布</span>
            <span className="card-subtitle">按 run 状态汇总</span>
          </div>
          <StatusDonut byStatus={byStatus} total={stats?.total_runs ?? 0} />
        </div>
        <div className="card chart-card">
          <div className="card-title">
            <span>近 7 日任务趋势</span>
            <span className="card-subtitle">按创建日期统计（当前项目最近 200 条）</span>
          </div>
          <RunTrendBars runs={trendRuns} days={7} />
        </div>
      </div>

      <div className="card">
        <div className="tabs">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.key}
              className={`tab ${status === tab.key ? 'active' : ''}`}
              onClick={() => applyFilters({ status: tab.key })}
            >
              {tab.label} · {fmtNum(tabCount(tab.key))}
            </button>
          ))}
        </div>
        <div className="form-inline" style={{ marginBottom: 12 }}>
          <div style={{ flex: 1, minWidth: 240 }}>
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') submitSearch()
              }}
              placeholder="搜索任务 ID、标题、运行 ID 或提交人…"
              aria-label="搜索任务"
            />
          </div>
          <select
            value={providerFilter}
            onChange={(e) => applyFilters({ provider: e.target.value })}
            style={{ width: 180 }}
            aria-label="按 Provider 筛选"
          >
            <option value="">全部 Provider</option>
            {providers.map((p) => (
              <option key={p.name} value={p.name}>
                {p.display_name} ({p.name})
              </option>
            ))}
          </select>
          <button className="btn" onClick={submitSearch}>
            搜索
          </button>
          {(search || appliedSearch || providerFilter || status) && (
            <button
              className="btn"
              onClick={() => {
                setSearch('')
                setAppliedSearch('')
                setProviderFilter('')
                setStatus('')
                setPage(0)
              }}
            >
              重置
            </button>
          )}
          <span className="small muted">共 {fmtNum(total)} 条</span>
        </div>
        {loading ? (
          <div className="empty">加载中…</div>
        ) : runs.length === 0 ? (
          <div className="empty">
            暂无任务。点击右上角「新建排障任务」，使用内置 benchmark 任务体验完整的异步执行链路。
          </div>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>状态</th>
                  <th>任务</th>
                  <th>Provider / 模型</th>
                  <th>步数</th>
                  <th>Tokens</th>
                  <th>耗时</th>
                  <th>验证</th>
                  <th>提交人</th>
                  <th>创建时间</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr
                    key={run.id}
                    className="clickable"
                    tabIndex={0}
                    role="link"
                    onClick={() => navigate(`/runs/${run.id}`)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        navigate(`/runs/${run.id}`)
                      }
                    }}
                  >
                    <td>
                      <StatusBadge status={run.status} />
                      {run.failure_reason && run.status !== 'succeeded' && (
                        <div className="small faint" style={{ marginTop: 3 }}>
                          {failureLabel(run.failure_reason)}
                        </div>
                      )}
                    </td>
                    <td>
                      <div style={{ fontWeight: 550 }}>{run.task_title || run.task_id || '—'}</div>
                      <div className="small faint">
                        {run.task_id}
                        {run.replay_of_run_id ? ' · 回放' : ''}
                        {run.resume_count > 0 ? ` · 续跑 ${run.resume_count} 次` : ''}
                      </div>
                    </td>
                    <td>
                      <div>{run.provider}</div>
                      <div className="small faint">{run.model || '—'}</div>
                    </td>
                    <td>{run.current_step}</td>
                    <td>{fmtNum(run.total_tokens)}</td>
                    <td>{fmtDuration(run.duration_ms)}</td>
                    <td>
                      <PassBadge run={run} />
                    </td>
                    <td className="small muted">{run.created_by || '—'}</td>
                    <td className="small muted">{fmtTime(run.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {total > PAGE_SIZE && (
          <div className="pagination">
            <button className="btn btn-small" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
              上一页
            </button>
            <span className="small muted">
              第 {page + 1} / {totalPages} 页
            </span>
            <button
              className="btn btn-small"
              disabled={page + 1 >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            >
              下一页
            </button>
          </div>
        )}
      </div>

      <RunCreateModal
        open={modalOpen}
        tasks={tasks}
        providers={providers}
        profiles={profiles}
        meta={meta}
        onClose={() => setModalOpen(false)}
        onCreated={(run) => {
          setModalOpen(false)
          navigate(`/runs/${run.id}`)
        }}
      />
    </div>
  )
}
