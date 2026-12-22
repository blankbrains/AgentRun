import { useEffect, useMemo, useState } from 'react'
import { api, getOperatorActor, getOperatorRoles } from '../api'
import type { BenchmarkTask, HarnessProfileInfo, MetaInfo, ProviderInfo, RunDetail } from '../types'
import { categoryLabel, difficultyLabel, parseJsonSafe } from '../utils'

interface Props {
  open: boolean
  tasks: BenchmarkTask[]
  providers: ProviderInfo[]
  profiles?: HarnessProfileInfo[]
  meta?: MetaInfo | null
  fixedTaskId?: string
  defaultTaskId?: string
  onClose: () => void
  onCreated: (run: RunDetail) => void
}

const CONFIG_PLACEHOLDER = `{
  "limits": { "max_steps": 12 },
  "context": { "strategy": "optimized" }
}`

const CUSTOM_WORKSPACE_PLACEHOLDER = `{
  "type": "files",
  "files": [{ "path": "app/main.py", "content": "print('hello')\\n" }]
}`

const ROLE_CHOICES = ['admin', 'requester', 'approver', 'viewer']

export function RunCreateModal({
  open,
  tasks,
  providers,
  profiles = [],
  meta = null,
  fixedTaskId,
  defaultTaskId,
  onClose,
  onCreated,
}: Props) {
  const [mode, setMode] = useState<'benchmark' | 'custom'>('benchmark')
  const [taskId, setTaskId] = useState(fixedTaskId || defaultTaskId || '')
  const [profile, setProfile] = useState('')
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [configText, setConfigText] = useState('')
  const [customId, setCustomId] = useState('')
  const [customTitle, setCustomTitle] = useState('')
  const [customIssue, setCustomIssue] = useState('')
  const [customTest, setCustomTest] = useState('')
  const [customWorkspace, setCustomWorkspace] = useState('')
  const [actorInput, setActorInput] = useState('')
  const [rolesInput, setRolesInput] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const rolesRequired = Boolean(meta?.auth_require_roles)

  useEffect(() => {
    if (!open) return
    setMode(fixedTaskId ? 'benchmark' : 'benchmark')
    setTaskId(fixedTaskId || defaultTaskId || tasks[0]?.id || '')
    setProfile('')
    const defaultProvider = providers.find((p) => p.is_default) || providers[0]
    setProvider(defaultProvider?.name || '')
    setModel('')
    setConfigText('')
    setCustomId('')
    setCustomTitle('')
    setCustomIssue('')
    setCustomTest('')
    setCustomWorkspace('')
    setActorInput(getOperatorActor())
    setRolesInput(getOperatorRoles())
    setError(null)
    setSubmitting(false)
  }, [open, fixedTaskId, defaultTaskId, tasks, providers, rolesRequired])

  const selectedTask = useMemo(() => tasks.find((t) => t.id === taskId), [tasks, taskId])
  const selectedProvider = useMemo(() => providers.find((p) => p.name === provider), [providers, provider])
  const selectedProfile = useMemo(() => profiles.find((p) => p.name === profile), [profiles, profile])

  if (!open) return null

  const submit = async () => {
    const parsedConfig = parseJsonSafe(configText)
    if (!parsedConfig.ok) {
      setError(parsedConfig.error || '配置无效')
      return
    }
    const config: Record<string, any> = { ...(parsedConfig.value || {}) }
    if (profile) {
      config.harness = { ...(config.harness || {}), profile }
    }
    if (mode === 'benchmark' && !taskId) {
      setError('请选择任务')
      return
    }
    if (mode === 'custom' && !customId.trim()) {
      setError('请输入自定义任务 ID')
      return
    }
    const roles = rolesInput.trim()
    if (rolesRequired && !roles) {
      setError('服务端已开启角色校验（AGENTRUN_AUTH_REQUIRE_ROLES=true），请先填写操作者角色，例如 admin 或 requester')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      let run: RunDetail
      if (mode === 'custom') {
        let workspace: Record<string, any> = {}
        if (customWorkspace.trim()) {
          const parsedWorkspace = parseJsonSafe(customWorkspace)
          if (!parsedWorkspace.ok) {
            setError(`工作区 JSON 无效：${parsedWorkspace.error || ''}`)
            setSubmitting(false)
            return
          }
          workspace = parsedWorkspace.value || {}
        }
        run = await api.createRun({
          task: {
            id: customId.trim(),
            title: customTitle.trim() || customId.trim(),
            issue: customIssue.trim(),
            test_command: customTest.trim(),
            workspace,
          },
          provider: provider || undefined,
          model: model.trim() || undefined,
          config,
          actor: actorInput.trim() || undefined,
          roles: roles || undefined,
        })
      } else {
        run = await api.createRun({
          task_id: taskId,
          provider: provider || undefined,
          model: model.trim() || undefined,
          config,
          actor: actorInput.trim() || undefined,
          roles: roles || undefined,
        })
      }
      onCreated(run)
    } catch (err: any) {
      const raw = err?.message || String(err)
      if (raw.includes('role required') && rolesRequired) {
        setError(`${raw}。请在「提交身份」中填写角色（例如 admin 或 requester）后重新提交。`)
      } else if (raw.includes('approval must be performed by a different actor')) {
        setError(`${raw}。当前操作者与提交人相同，请切换为另一名审批人。`)
      } else {
        setError(raw)
      }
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
        {error && (
          <div className="alert alert-danger">
            <div>{error}</div>
            {error.includes('role required') && (
              <div className="small" style={{ marginTop: 6 }}>
                服务端当前开启了 AGENTRUN_AUTH_REQUIRE_ROLES=true。请在左侧「操作者身份」中填写角色，或在下方身份区填写后提交。
              </div>
            )}
          </div>
        )}

        <div className="identity-box">
          <div className="identity-box-title">
            提交身份
            {rolesRequired ? (
              <span className="badge badge-warning badge-plain" style={{ marginLeft: 6 }}>
                服务端开启角色校验
              </span>
            ) : (
              <span className="badge badge-success badge-plain" style={{ marginLeft: 6 }}>
                服务端未强制角色
              </span>
            )}
          </div>
          <div className="form-grid-2">
            <div className="form-row" style={{ marginBottom: 6 }}>
              <label>操作者角色</label>
              <div className="role-chips">
                {ROLE_CHOICES.map((role) => {
                  const current = rolesInput.split(',').map((r) => r.trim()).filter(Boolean)
                  const active = current.includes(role)
                  return (
                    <button
                      type="button"
                      key={role}
                      className={`chip ${active ? 'active' : ''}`}
                      onClick={() => {
                        const next = active ? current.filter((r) => r !== role) : [...current, role]
                        setRolesInput(next.join(','))
                      }}
                    >
                      {role}
                    </button>
                  )
                })}
              </div>
              <input
                type="text"
                value={rolesInput}
                onChange={(e) => setRolesInput(e.target.value)}
                placeholder="admin,approver"
                aria-label="Submit roles"
              />
              {rolesRequired && !rolesInput.trim() && (
                <div className="small" style={{ color: 'var(--danger)', marginTop: 4 }}>
                  服务端开启角色校验，请选择或填写角色后再提交。
                </div>
              )}
            </div>
            <div className="form-row" style={{ marginBottom: 6 }}>
              <label>操作者标识（写入 created_by，用于职责分离）</label>
              <input
                type="text"
                value={actorInput}
                onChange={(e) => setActorInput(e.target.value)}
                placeholder="例如 alice"
                aria-label="Submit actor"
              />
            </div>
          </div>
          <div className="small faint">
            角色与标识会随本次请求发送；留空时沿用左侧「操作者身份」中的值。
          </div>
        </div>

        {!fixedTaskId && (
          <div className="tabs" style={{ marginBottom: 12 }}>
            <button className={`tab ${mode === 'benchmark' ? 'active' : ''}`} onClick={() => setMode('benchmark')}>
              Benchmark 任务
            </button>
            <button className={`tab ${mode === 'custom' ? 'active' : ''}`} onClick={() => setMode('custom')}>
              自定义任务
            </button>
          </div>
        )}
        {mode === 'benchmark' ? (
          !fixedTaskId && (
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
          )
        ) : (
          <>
            <div className="form-grid-2">
              <div className="form-row">
                <label>任务 ID</label>
                <input
                  type="text"
                  value={customId}
                  onChange={(e) => setCustomId(e.target.value)}
                  placeholder="例如 internal-bug-001"
                />
              </div>
              <div className="form-row">
                <label>标题（可选）</label>
                <input
                  type="text"
                  value={customTitle}
                  onChange={(e) => setCustomTitle(e.target.value)}
                  placeholder="一句话描述"
                />
              </div>
            </div>
            <div className="form-row">
              <label>问题描述</label>
              <textarea
                rows={3}
                value={customIssue}
                onChange={(e) => setCustomIssue(e.target.value)}
                placeholder="描述需要修复/分析的问题"
              />
            </div>
            <div className="form-row">
              <label>验证命令（可选，留空不验证）</label>
              <input
                type="text"
                value={customTest}
                onChange={(e) => setCustomTest(e.target.value)}
                placeholder="pytest -q"
              />
            </div>
            <div className="form-row">
              <label>工作区定义 JSON（可选）</label>
              <textarea
                rows={3}
                value={customWorkspace}
                onChange={(e) => setCustomWorkspace(e.target.value)}
                placeholder={CUSTOM_WORKSPACE_PLACEHOLDER}
              />
            </div>
          </>
        )}
        {mode === 'benchmark' && selectedTask && (
          <div className="alert alert-info" style={{ marginBottom: 12 }}>
            <div className="small" style={{ fontWeight: 600, marginBottom: 4 }}>
              {selectedTask.id} · {categoryLabel(selectedTask.category)} · {difficultyLabel(selectedTask.difficulty)}
            </div>
            <div className="small" style={{ lineHeight: 1.55 }}>
              {selectedTask.issue}
            </div>
          </div>
        )}
        <div className="form-grid-2">
          <div className="form-row">
            <label>Harness Profile</label>
            <select value={profile} onChange={(e) => setProfile(e.target.value)}>
              <option value="">服务端默认 Profile</option>
              {profiles.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.display_name} ({p.name})
                </option>
              ))}
            </select>
            {selectedProfile?.description && (
              <div className="small faint" style={{ marginTop: 4 }}>
                {selectedProfile.description}
              </div>
            )}
          </div>
          <div className="form-row">
            <label>Provider</label>
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              {providers.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.display_name} ({p.model}){p.api_key_configured || !p.requires_api_key ? '' : ' · 未配置 Key'}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="form-grid-2">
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
          <button
            className="btn btn-primary"
            onClick={submit}
            disabled={submitting || (mode === 'benchmark' ? !taskId : !customId.trim())}
          >
            {submitting ? '提交中…' : '提交执行'}
          </button>
        </div>
      </div>
    </div>
  )
}
