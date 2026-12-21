import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, PROJECT_CHANGED_EVENT } from '../api'
import { usePolling } from '../hooks/usePolling'
import type { PendingApprovalItem } from '../types'
import { fmtDuration, fmtTime } from '../utils'

const RISK_COLORS: Record<string, string> = {
  high: 'var(--danger)',
  medium: 'var(--warning, #b45309)',
  low: 'var(--success)',
}

export function ApprovalCenterPage() {
  const navigate = useNavigate()
  const [items, setItems] = useState<PendingApprovalItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [projectTick, setProjectTick] = useState(0)

  useEffect(() => {
    const onProject = () => setProjectTick((n) => n + 1)
    window.addEventListener(PROJECT_CHANGED_EVENT, onProject)
    return () => window.removeEventListener(PROJECT_CHANGED_EVENT, onProject)
  }, [])

  const load = useCallback(async () => {
    try {
      const res = await api.listPendingApprovals()
      setItems(res.items)
      setError(null)
    } catch (err: any) {
      setError(err?.message || String(err))
    } finally {
      setLoading(false)
    }
  }, [projectTick])

  useEffect(() => {
    load()
  }, [load])

  usePolling(load, 4000)

  const decide = async (item: PendingApprovalItem, decision: 'approved' | 'rejected') => {
    setBusyId(item.run_id)
    setNotice(null)
    try {
      await api.approveRun(item.run_id, decision)
      setNotice(
        decision === 'approved'
          ? `已批准 ${item.task_title || item.task_id}，任务将从检查点恢复执行。`
          : `已拒绝 ${item.task_title || item.task_id} 的工具调用，模型将收到拒绝原因。`,
      )
      await load()
    } catch (err: any) {
      const raw = err?.message || String(err)
      if (raw.includes('approval must be performed by a different actor')) {
        setError(`${raw}。当前操作者与提交人相同，请切换为另一名审批人（修改左侧「操作者标识」）。`)
      } else if (raw.includes('role required')) {
        setError(`${raw}。请在左侧「操作者身份」中填写审批角色（approver 或 admin）。`)
      } else {
        setError(raw)
      }
    } finally {
      setBusyId(null)
    }
  }

  const highRiskCount = items.reduce(
    (acc, item) => acc + item.gated_tool_calls.filter((c) => c.risk === 'high').length,
    0,
  )

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">审批中心</h1>
          <p className="page-subtitle">
            跨任务汇总所有处于 waiting_approval 的运行：查看风险等级与预览，直接批准或拒绝，再跳转到任务详情查看完整轨迹
          </p>
        </div>
        <button className="btn" onClick={load}>
          刷新
        </button>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}
      {notice && <div className="alert alert-info">{notice}</div>}

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">待审批任务</div>
          <div className="stat-value">{items.length}</div>
          <div className="stat-hint">每 4 秒自动刷新</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">待审批工具调用</div>
          <div className="stat-value">{items.reduce((acc, it) => acc + it.gated_tool_calls.length, 0)}</div>
          <div className="stat-hint">gated_ids 总数</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">高风险调用</div>
          <div className="stat-value">{highRiskCount}</div>
          <div className="stat-hint">risk=high，建议优先人工确认</div>
        </div>
      </div>

      <div className="card">
        {loading ? (
          <div className="empty">加载中…</div>
        ) : items.length === 0 ? (
          <div className="empty">
            当前没有等待审批的任务。启用 approval 或 coding_strict Profile 的运行在触发手工审批时会出现在这里。
          </div>
        ) : (
          items.map((item) => (
            <div key={item.run_id} className="tl-item" style={{ borderBottom: '1px solid var(--border, #eee)', paddingBottom: 12 }}>
              <div className="tl-dot verify">A</div>
              <div className="tl-body">
                <div className="tl-head">
                  <span>
                    <a
                      href={`/runs/${item.run_id}`}
                      onClick={(e) => {
                        e.preventDefault()
                        navigate(`/runs/${item.run_id}`)
                      }}
                      style={{ fontWeight: 600 }}
                    >
                      {item.task_title || item.task_id || item.run_id.slice(0, 8)}
                    </a>{' '}
                    <span className="small faint mono">{item.run_id.slice(0, 8)}</span>
                    {item.harness_profile && (
                      <span className="badge badge-purple badge-plain" style={{ marginLeft: 6 }}>
                        {item.harness_profile}
                      </span>
                    )}
                  </span>
                  <span className="tl-meta">
                    <span>Step {item.step}</span>
                    {item.project_id && <span>项目 {item.project_id}</span>}
                    {item.waiting_since && <span>等待 {fmtDuration(Date.now() - new Date(item.waiting_since).getTime())}</span>}
                    <span>{item.created_by || '—'}</span>
                    <span>{fmtTime(item.waiting_since)}</span>
                  </span>
                </div>

                {item.gated_tool_calls.map((c) => {
                  const color = RISK_COLORS[c.risk] || RISK_COLORS.medium
                  return (
                    <div key={c.id} className="tl-pre" style={{ borderLeft: `3px solid ${color}`, paddingLeft: 8 }}>
                      <span className="badge badge-plain" style={{ color, borderColor: color }}>
                        {c.risk}
                      </span>{' '}
                      <span className="mono">{c.name}</span>
                      {c.preview ? `\n${c.preview}` : ''}
                    </div>
                  )
                })}

                <div className="actions-row" style={{ marginTop: 8 }}>
                  <button
                    className="btn btn-primary btn-small"
                    disabled={busyId !== null}
                    onClick={() => decide(item, 'approved')}
                  >
                    {busyId === item.run_id ? '处理中…' : '批准全部'}
                  </button>
                  <button
                    className="btn btn-danger btn-small"
                    disabled={busyId !== null}
                    onClick={() => decide(item, 'rejected')}
                  >
                    拒绝全部
                  </button>
                  <button className="btn btn-small" onClick={() => navigate(`/runs/${item.run_id}`)}>
                    查看轨迹
                  </button>
                </div>
              </div>
            </div>
          ))
        )}
      </div>

      <div className="small faint" style={{ marginTop: 10 }}>
        审批人可通过服务端 <code>AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true</code> 强制与提交人分离；审批角色校验由{' '}
        <code>AGENTRUN_AUTH_REQUIRE_ROLES=true</code> 与 <code>X-AgentRun-Roles</code> 控制（当前页面按匿名/兼容模式工作）。
      </div>
    </div>
  )
}
