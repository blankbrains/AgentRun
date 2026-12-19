import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import type { BenchmarkTask, ProviderInfo, RunDetail } from '../types'
import { categoryLabel, parseJsonSafe } from '../utils'

interface Props {
  open: boolean
  tasks: BenchmarkTask[]
  providers: ProviderInfo[]
  fixedTaskId?: string
  defaultTaskId?: string
  onClose: () => void
  onCreated: (run: RunDetail) => void
}

const CONFIG_PLACEHOLDER = `{
  "limits": { "max_steps": 12 },
  "context": { "strategy": "optimized" }
}`

export function RunCreateModal({ open, tasks, providers, fixedTaskId, defaultTaskId, onClose, onCreated }: Props) {
  const [taskId, setTaskId] = useState(fixedTaskId || defaultTaskId || '')
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [configText, setConfigText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!open) return
    setTaskId(fixedTaskId || defaultTaskId || tasks[0]?.id || '')
    const defaultProvider = providers.find((p) => p.is_default) || providers[0]
    setProvider(defaultProvider?.name || '')
    setModel('')
    setConfigText('')
    setError(null)
    setSubmitting(false)
  }, [open, fixedTaskId, defaultTaskId, tasks, providers])

  const selectedTask = useMemo(() => tasks.find((t) => t.id === taskId), [tasks, taskId])
  const selectedProvider = useMemo(() => providers.find((p) => p.name === provider), [providers, provider])

  if (!open) return null

  const submit = async () => {
    if (!taskId) {
      setError('请选择任务')
      return
    }
    const parsedConfig = parseJsonSafe(configText)
    if (!parsedConfig.ok) {
      setError(parsedConfig.error || '配置无效')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const run = await api.createRun({
        task_id: taskId,
        provider: provider || undefined,
        model: model.trim() || undefined,
        config: parsedConfig.value,
      })
      onCreated(run)
    } catch (err: any) {
      setError(err?.message || String(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="modal-overlay" onMouseDown={(e) => e.target === e.currentTarget && !submitting && onClose()}>
      <div className="modal">
        <div className="modal-header">
          <div className="modal-title">创建排障任务</div>
          <button className="btn btn-small" onClick={onClose} disabled={submitting}>
            关闭
          </button>
        </div>
        {error && <div className="alert alert-danger">{error}</div>}
        {!fixedTaskId && (
          <div className="form-row">
            <label>Benchmark 任务</label>
            <select value={taskId} onChange={(e) => setTaskId(e.target.value)}>
              {tasks.map((task) => (
                <option key={task.id} value={task.id}>
                  {task.id} · {task.title}
                </option>
              ))}
            </select>
          </div>
        )}
        {selectedTask && (
          <div className="alert alert-info" style={{ marginBottom: 12 }}>
            <div className="small" style={{ fontWeight: 600, marginBottom: 4 }}>
              {selectedTask.id} · {categoryLabel(selectedTask.category)} · {selectedTask.difficulty}
            </div>
            <div className="small" style={{ lineHeight: 1.55 }}>
              {selectedTask.issue}
            </div>
          </div>
        )}
        <div className="form-grid-2">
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
          <div className="form-row">
            <label>模型覆盖（可选）</label>
            <input
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder={selectedProvider?.model || '使用 Provider 默认模型'}
            />
          </div>
        </div>
        <div className="form-row">
          <label>高级运行配置（JSON，可选）</label>
          <textarea
            rows={4}
            value={configText}
            onChange={(e) => setConfigText(e.target.value)}
            placeholder={CONFIG_PLACEHOLDER}
          />
        </div>
        <div className="actions-row" style={{ justifyContent: 'flex-end', marginTop: 6 }}>
          <button className="btn" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={submitting || !taskId}>
            {submitting ? '提交中…' : '提交执行'}
          </button>
        </div>
      </div>
    </div>
  )
}
