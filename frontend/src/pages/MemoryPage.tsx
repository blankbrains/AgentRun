import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, PROJECT_CHANGED_EVENT } from '../api'
import { ConfirmDialog } from '../components/ConfirmDialog'
import type { MemoryItem } from '../types'
import { fmtTime } from '../utils'

const KIND_LABELS: Record<string, string> = {
  success_pattern: '成功经验',
  failure_lesson: '失败教训',
  insight: '操作洞察',
}

function kindBadge(kind: string) {
  const cls = kind === 'success_pattern' ? 'badge-success' : kind === 'failure_lesson' ? 'badge-danger' : 'badge-info'
  return <span className={`badge ${cls}`}>{KIND_LABELS[kind] || kind}</span>
}

export function MemoryPage() {
  const [items, setItems] = useState<MemoryItem[]>([])
  const [kind, setKind] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [confirmItem, setConfirmItem] = useState<MemoryItem | null>(null)
  const [projectTick, setProjectTick] = useState(0)

  useEffect(() => {
    const onProject = () => setProjectTick((n) => n + 1)
    window.addEventListener(PROJECT_CHANGED_EVENT, onProject)
    return () => window.removeEventListener(PROJECT_CHANGED_EVENT, onProject)
  }, [])

  const load = useCallback(async () => {
    try {
      const res = await api.listMemories({ kind: kind || undefined, includeInactive: true })
      setItems(res.items)
      setError(null)
    } catch (err: any) {
      setError(err?.message || String(err))
    } finally {
      setLoading(false)
    }
  }, [kind, projectTick])

  useEffect(() => {
    load()
  }, [load])

  const deactivate = async (item: MemoryItem) => {
    setBusyId(item.id)
    try {
      await api.deleteMemory(item.id)
      setConfirmItem(null)
      await load()
    } catch (err: any) {
      setError(err?.message || String(err))
    } finally {
      setBusyId(null)
    }
  }

  const activeItems = items.filter((i) => i.active)
  const successCount = activeItems.filter((i) => i.kind === 'success_pattern').length
  const failCount = activeItems.filter((i) => i.kind === 'failure_lesson').length
  const totalHits = activeItems.reduce((acc, i) => acc + (i.hit_count || 0), 0)

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">长期记忆与经验沉淀</h1>
          <p className="page-subtitle">
            Harness 的长期记忆层：按任务类别隔离，只沉淀「验证通过的成功经验」与「任务级失败教训」，检索后按 Token 预算注入上下文，并追踪命中次数
          </p>
        </div>
        <button className="btn" onClick={load}>
          刷新
        </button>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">活跃记忆数</div>
          <div className="stat-value">{activeItems.length}</div>
          <div className="stat-hint">已停用 {items.length - activeItems.length} 条不参与召回</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">成功经验</div>
          <div className="stat-value">{successCount}</div>
          <div className="stat-hint">仅来自单测验证通过的任务</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">失败教训</div>
          <div className="stat-value">{failCount}</div>
          <div className="stat-hint">仅任务级失败（验证未过/步数/上下文/循环）</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">累计召回命中</div>
          <div className="stat-value">{totalHits}</div>
          <div className="stat-hint">每次注入上下文计一次命中</div>
        </div>
      </div>

      <div className="card">
        <div className="card-title">
          <span>记忆库</span>
          <span className="card-subtitle">作用域示例：category:off_by_one / task:py-fix-001 / global</span>
        </div>
        <div className="filter-chips">
          {[
            { key: '', label: '全部' },
            { key: 'success_pattern', label: '成功经验' },
            { key: 'failure_lesson', label: '失败教训' },
          ].map((tab) => (
            <button key={tab.key} className={`chip ${kind === tab.key ? 'active' : ''}`} onClick={() => setKind(tab.key)}>
              {tab.label}
            </button>
          ))}
        </div>
        {loading ? (
          <div className="empty">加载中…</div>
        ) : items.length === 0 ? (
          <div className="empty">
            还没有长期记忆。运行并完成任务后，Worker 会把「验证通过的成功经验 / 任务级失败教训」自动沉淀到这里；下一次同类任务会在预算内召回。
          </div>
        ) : (
          <div className="task-list">
            {items.map((item) => (
              <div key={item.id} className="task-card" style={{ opacity: item.active ? 1 : 0.55 }}>
                <div style={{ minWidth: 0 }}>
                  <div className="task-meta">
                    {kindBadge(item.kind)}
                    <span className="badge badge-muted badge-plain mono">{item.scope}</span>
                    <span className="badge badge-info badge-plain">置信度 {(item.confidence * 100).toFixed(0)}%</span>
                    <span className="badge badge-muted badge-plain">命中 {item.hit_count} 次</span>
                    {!item.active && <span className="badge badge-muted badge-plain">已停用</span>}
                  </div>
                  <div style={{ fontSize: 13, lineHeight: 1.65, marginBottom: 6, whiteSpace: 'pre-wrap' }}>{item.content}</div>
                  <div className="small faint">
                    创建于 {fmtTime(item.created_at)}
                    {item.source_task_id ? ` · 来源任务 ${item.source_task_id}` : ''}
                    {item.source_run_id ? (
                      <>
                        {' '}
                        · 来源运行{' '}
                        <Link to={`/runs/${item.source_run_id}`} className="mono">
                          {item.source_run_id.slice(0, 8)}
                        </Link>
                      </>
                    ) : null}
                  </div>
                </div>
                {item.active && (
                  <button className="btn btn-small" disabled={busyId === item.id} onClick={() => setConfirmItem(item)}>
                    {busyId === item.id ? '处理中…' : '停用'}
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmItem !== null}
        title="停用记忆"
        message={
          confirmItem
            ? `停用后该记忆不再参与后续运行的召回：\n${confirmItem.content.slice(0, 160)}${confirmItem.content.length > 160 ? '…' : ''}\n\n确认停用？`
            : ''
        }
        confirmLabel="停用"
        danger
        busy={busyId === confirmItem?.id}
        onCancel={() => {
          if (busyId === null) setConfirmItem(null)
        }}
        onConfirm={() => {
          if (confirmItem) void deactivate(confirmItem)
        }}
      />
    </div>
  )
}
