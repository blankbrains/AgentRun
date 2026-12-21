import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, streamRun } from '../api'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { PassBadge, StatusBadge } from '../components/StatusBadge'
import { Timeline } from '../components/Timeline'
import { usePolling } from '../hooks/usePolling'
import type { Judgement, RunDetail, TokenUsageRow, TraceEvent } from '../types'
import { failureLabel, fmtCost, fmtDuration, fmtNum, fmtTime, isTerminal } from '../utils'

export function RunDetailPage() {
  const { runId = '' } = useParams()
  const navigate = useNavigate()
  const [run, setRun] = useState<RunDetail | null>(null)
  const [events, setEvents] = useState<TraceEvent[]>([])
  const [tokens, setTokens] = useState<TokenUsageRow[]>([])
  const [judgements, setJudgements] = useState<Judgement[]>([])
  const [checkpoints, setCheckpoints] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [streamError, setStreamError] = useState<string | null>(null)
  const [live, setLive] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [replayMode, setReplayMode] = useState<'full' | 'tool_snapshot'>('full')
  const [confirmCancel, setConfirmCancel] = useState(false)
  const [reloadNonce, setReloadNonce] = useState(0)
  const eventIdsRef = useRef<Set<string>>(new Set())

  const refreshAll = useCallback(async () => {
    if (!runId) return
    try {
      const [runRes, traceRes, cpRes, judgeRes] = await Promise.all([
        api.getRun(runId),
        api.getTrace(runId),
        api.getCheckpoints(runId),
        api.getJudgements(runId),
      ])
      setRun(runRes)
      setEvents(traceRes.events)
      setTokens(traceRes.tokens)
      setCheckpoints(cpRes.items)
      setJudgements(judgeRes.items.length ? judgeRes.items : runRes.judgements || [])
      eventIdsRef.current = new Set(traceRes.events.map((e) => e.event_id))
      setLoadError(null)
    } catch (err: any) {
      setLoadError(err?.message || String(err))
    } finally {
      setLoading(false)
    }
  }, [runId])

  useEffect(() => {
    setLoading(true)
    setEvents([])
    setTokens([])
    setCheckpoints([])
    setJudgements([])
    setStreamError(null)
    setActionError(null)
    setActionInfo(null)
    eventIdsRef.current = new Set()
    refreshAll()
  }, [refreshAll, reloadNonce])

  // Live SSE stream: only connect after the first load confirms the run is
  // non-terminal, and keep retrying with exponential backoff instead of
  // falling back to polling forever.
  const runStatus = run?.status
  const isTerminalStatus = runStatus ? isTerminal(runStatus) : false
  const runLoaded = run !== null
  useEffect(() => {
    if (!runId || !runLoaded) return
    if (isTerminalStatus) {
      setLive(false)
      return
    }
    const controller = new AbortController()
    let active = true
    let retryDelay = 1000
    let retryTimer: number | null = null
    let endedCleanly = false
    setLive(true)

    const connect = () => {
      if (!active) return
      streamRun(
        runId,
        {
          onSnapshot: (snapshot) => {
            if (!active) return
            retryDelay = 1000
            setStreamError(null)
            setRun(snapshot.run)
            setEvents(snapshot.events)
            setTokens(snapshot.tokens)
            setJudgements(snapshot.judgements)
            eventIdsRef.current = new Set(snapshot.events.map((e) => e.event_id))
            setLive(!isTerminal(snapshot.run.status))
            setLoading(false)
          },
          onEvent: (event) => {
            if (!active) return
            if (eventIdsRef.current.has(event.event_id)) return
            eventIdsRef.current.add(event.event_id)
            setEvents((prev) => [...prev, event])
            const p = event.payload || {}
            if (event.type === 'llm.response' && p.usage) {
              setTokens((prev) => [
                ...prev,
                {
                  step: p.step,
                  provider: p.provider,
                  model: p.model,
                  prompt_tokens: p.usage.prompt_tokens || 0,
                  completion_tokens: p.usage.completion_tokens || 0,
                  total_tokens: p.usage.total_tokens || 0,
                  latency_ms: p.latency_ms || 0,
                },
              ])
              setRun((prev) =>
                prev
                  ? {
                      ...prev,
                      status: prev.status === 'queued' ? 'running' : prev.status,
                      total_prompt_tokens: prev.total_prompt_tokens + (p.usage.prompt_tokens || 0),
                      total_completion_tokens: prev.total_completion_tokens + (p.usage.completion_tokens || 0),
                      total_tokens: prev.total_tokens + (p.usage.total_tokens || 0),
                      total_llm_latency_ms: prev.total_llm_latency_ms + (p.latency_ms || 0),
                      current_step: Math.max(prev.current_step, Number(p.step ?? 0)),
                    }
                  : prev,
              )
            }
            if (event.type === 'run.started') {
              setRun((prev) =>
                prev
                  ? {
                      ...prev,
                      status: 'running',
                      current_step: Number(p.step ?? prev.current_step),
                      failure_reason: null,
                      error: null,
                    }
                  : prev,
              )
            }
            if (event.type === 'approval.requested') {
              setRun((prev) => (prev ? { ...prev, status: 'waiting_approval' } : prev))
            }
            if (event.type === 'approval.resolved') {
              setRun((prev) => (prev ? { ...prev, status: 'running' } : prev))
            }
            if (event.type === 'run.finished' || event.type === 'run.failed' || event.type === 'run.cancelled') {
              endedCleanly = true
              setLive(false)
              setRun((prev) =>
                prev
                  ? {
                      ...prev,
                      status: p.status || prev.status,
                      failure_reason: p.failure_reason ?? prev.failure_reason,
                      error: p.error ?? prev.error,
                      verification_passed: event.type === 'run.finished' ? (p.passed ?? prev.verification_passed) : prev.verification_passed,
                    }
                  : prev,
              )
              window.setTimeout(() => {
                refreshAll()
              }, 350)
            }
          },
          onEnd: () => {
            if (!active) return
            endedCleanly = true
            setLive(false)
            refreshAll()
          },
          onError: (error) => {
            if (!active) return
            setStreamError(error.message)
            setLive(false)
            // Reconnect with exponential backoff; polling covers the gap.
            retryTimer = window.setTimeout(() => {
              if (active) {
                setLive(true)
                connect()
              }
            }, retryDelay)
            retryDelay = Math.min(retryDelay * 2, 30000)
          },
        },
        controller.signal,
      ).finally(() => {
        if (!endedCleanly && active && retryTimer === null) {
          setLive(false)
        }
      })
    }

    connect()
    return () => {
      active = false
      if (retryTimer !== null) window.clearTimeout(retryTimer)
      controller.abort()
    }
  }, [runId, reloadNonce, refreshAll, isTerminalStatus, runLoaded])

  // Polling fallback while SSE is unavailable (or before the first snapshot
  // tells us the run is terminal).
  const needsPolling = !(run && isTerminal(run.status)) && (streamError !== null || !live)
  usePolling(
    () => {
      if (streamError) refreshAll()
    },
    3000,
    needsPolling && streamError !== null,
  )

  const doAction = async (name: string, fn: () => Promise<void>) => {
    setBusy(name)
    setActionError(null)
    setActionInfo(null)
    try {
      await fn()
    } catch (err: any) {
      setActionError(err?.message || String(err))
    } finally {
      setBusy(null)
    }
  }

  if (loading && !run) {
    return <div className="card empty">正在加载任务详情…</div>
  }
  if (loadError && !run) {
    return (
      <div className="card">
        <div className="alert alert-danger">加载失败：{loadError}</div>
        <Link to="/">返回任务列表</Link>
      </div>
    )
  }
  if (!run) {
    return <div className="card empty">任务不存在</div>
  }

  const terminal = isTerminal(run.status)
  const latestJudge = judgements[0]
  const verification = run.result?.verification || run.result?.last_verification
  const diff = run.result?.diff
  let pendingApproval: any = null
  let latestPlan: any = null
  for (const ev of events) {
    if (ev.type === 'approval.requested') pendingApproval = ev.payload
    else if (ev.type === 'approval.resolved' || ev.type === 'run.finished' || ev.type === 'run.failed' || ev.type === 'run.cancelled') {
      pendingApproval = null
    }
    if (ev.type === 'plan.updated') latestPlan = ev.payload
  }
  const planSteps: any[] = latestPlan?.steps || run.result?.plan || []
  const planRevision = latestPlan?.revision || 0

  return (
    <div>
      <div style={{ marginBottom: 10 }}>
        <Link to="/">← 返回任务列表</Link>
      </div>
      <div className="page-header">
        <div>
          <h1 className="page-title" style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            {run.task_title || run.task_id || '排障任务'}
            <StatusBadge status={run.status} />
            {terminal && <PassBadge run={run} />}
            {live && (
              <span className="badge badge-info">
                实时追踪中
              </span>
            )}
          </h1>
          <p className="page-subtitle">
            <span className="mono">{run.id}</span> · {run.provider}/{run.model} · 创建于 {fmtTime(run.created_at)}
            {run.replay_of_run_id && (
              <>
                {' '}
                · 回放自{' '}
                <Link to={`/runs/${run.replay_of_run_id}`} className="mono">
                  {run.replay_of_run_id.slice(0, 8)}
                </Link>{' '}
                ({run.replay_mode})
              </>
            )}
            {run.resume_count > 0 && ` · 已续跑 ${run.resume_count} 次`}
          </p>
        </div>
        <div className="actions-row">
          {!terminal && (
            <button
              className="btn btn-danger"
              disabled={busy !== null}
              onClick={() => setConfirmCancel(true)}
            >
              {busy === 'cancel' ? '取消中…' : '取消任务'}
            </button>
          )}
          {(run.status === 'failed' || run.status === 'cancelled') && (
            <button
              className="btn"
              disabled={busy !== null}
              onClick={() =>
                doAction('resume', async () => {
                  await api.resumeRun(run.id)
                  setActionInfo('任务已重新入队，将从最新检查点续跑。')
                  setReloadNonce((n) => n + 1)
                })
              }
            >
              {busy === 'resume' ? '续跑中…' : '从检查点续跑'}
            </button>
          )}
          {terminal && (
            <>
              <select
                value={replayMode}
                onChange={(e) => setReplayMode(e.target.value as 'full' | 'tool_snapshot')}
                style={{ width: 168 }}
                title="full: 回放 LLM 响应与工具快照；tool_snapshot: 实时 LLM + 回放工具快照"
              >
                <option value="full">全量回放 (LLM+工具)</option>
                <option value="tool_snapshot">工具快照回放</option>
              </select>
              <button
                className="btn"
                disabled={busy !== null}
                onClick={() =>
                  doAction('replay', async () => {
                    const replay = await api.replayRun(run.id, { mode: replayMode })
                    navigate(`/runs/${replay.id}`)
                  })
                }
              >
                {busy === 'replay' ? '创建回放…' : '回放'}
              </button>
              <button
                className="btn"
                disabled={busy !== null}
                onClick={() =>
                  doAction('judge', async () => {
                    const judgement = await api.judgeRun(run.id)
                    setJudgements((prev) => [judgement, ...prev])
                    setActionInfo('LLM Judge 评估完成。')
                  })
                }
              >
                {busy === 'judge' ? '评估中…' : 'LLM Judge 评估'}
              </button>
            </>
          )}
        </div>
      </div>

      {actionError && <div className="alert alert-danger">{actionError}</div>}
      {actionInfo && <div className="alert alert-info">{actionInfo}</div>}
      {streamError && (
        <div className="alert alert-warning">
          实时推送连接中断（{streamError}），已自动切换为轮询刷新。
        </div>
      )}
      {run.status === 'waiting_approval' && (
        <div className="alert alert-warning">
          <div style={{ fontWeight: 600, marginBottom: 4 }}>等待人工审批 · Harness 审批门控已暂停执行</div>
          <div className="small" style={{ marginBottom: 8 }}>
            {pendingApproval?.tool_calls?.length ? (
              <>
                <div style={{ marginBottom: 6 }}>待审批工具调用（风险等级为服务端评估，仅供审批参考）：</div>
                {pendingApproval.tool_calls.map((c: any) => {
                  const risk = c.risk || 'medium'
                  const color = risk === 'high' ? 'var(--danger)' : risk === 'low' ? 'var(--success)' : 'var(--warning, #b45309)'
                  return (
                    <div key={c.id} className="small" style={{ marginBottom: 4 }}>
                      <span className="badge badge-plain" style={{ color, borderColor: color }}>
                        {risk}
                      </span>{' '}
                      <span className="mono">{c.name}</span>
                      {c.preview ? <div className="tl-pre" style={{ marginTop: 2 }}>{c.preview}</div> : null}
                    </div>
                  )
                })}
              </>
            ) : (
              '任务已保存检查点并暂停，批准后将从当前步骤继续执行。'
            )}
          </div>
          <div className="actions-row">
            <button
              className="btn btn-primary btn-small"
              disabled={busy !== null}
              onClick={() =>
                doAction('approve', async () => {
                  await api.approveRun(run.id, 'approved')
                  setActionInfo('已批准工具调用，任务将从检查点恢复执行。')
                  setReloadNonce((n) => n + 1)
                })
              }
            >
              {busy === 'approve' ? '处理中…' : '批准执行'}
            </button>
            <button
              className="btn btn-danger btn-small"
              disabled={busy !== null}
              onClick={() =>
                doAction('approve', async () => {
                  await api.approveRun(run.id, 'rejected')
                  setActionInfo('已拒绝该工具调用，模型将收到拒绝原因并调整方案。')
                  setReloadNonce((n) => n + 1)
                })
              }
            >
              拒绝执行
            </button>
          </div>
        </div>
      )}
      {(run.failure_reason || run.error) && (
        <div className="alert alert-danger">
          <strong>执行失败 · {failureLabel(run.failure_reason)}</strong>
          {run.error ? `：${run.error}` : ''}
        </div>
      )}
      {run.status === 'succeeded' && run.verification_passed === true && (
        <div className="alert alert-success">自动验证通过：隐藏单测全部通过，修复完成。</div>
      )}

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">总 Token 消耗</div>
          <div className="stat-value">{fmtNum(run.total_tokens)}</div>
          <div className="stat-hint">
            prompt {fmtNum(run.total_prompt_tokens)} · completion {fmtNum(run.total_completion_tokens)}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">执行步数</div>
          <div className="stat-value">{run.current_step}</div>
          <div className="stat-hint">检查点 {checkpoints.length} 个</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">端到端耗时</div>
          <div className="stat-value">{fmtDuration(run.duration_ms)}</div>
          <div className="stat-hint">LLM 调用累计 {fmtDuration(run.total_llm_latency_ms)}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">成本（USD）</div>
          <div className="stat-value">{fmtCost(run.result?.cost_usd)}</div>
          <div className="stat-hint">
            {run.config?.harness?.profile ? `Profile: ${run.config.harness.profile}` : '服务端默认 Profile'}
            {run.created_by && run.created_by !== 'anonymous' ? ` · 提交人 ${run.created_by}` : ''}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">自动验证</div>
          <div className="stat-value" style={{ fontSize: 18 }}>
            {run.verification_passed === true
              ? '通过'
              : run.verification_passed === false
                ? '未通过'
                : run.status === 'running' || run.status === 'queued' || run.status === 'waiting_approval'
                  ? '等待中'
                  : '未执行'}
          </div>
          <div className="stat-hint">{verification?.command || '隐藏测试命令'}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">LLM Judge 评分</div>
          <div className="stat-value">{latestJudge ? `${latestJudge.score.toFixed(1)} / 5` : '—'}</div>
          <div className="stat-hint">
            {latestJudge ? `${latestJudge.judge_provider} · ${latestJudge.judge_model}` : '点击右上角进行评估'}
          </div>
        </div>
      </div>

      <div className="two-col">
        <div className="card">
          <div className="card-title">
            <span>执行轨迹时间线</span>
            <span className="card-subtitle">
              LLM 决策 → 工具调用 → 沙箱验证 → 检查点{live ? ' · SSE 实时推送' : ''}
            </span>
          </div>
          <Timeline events={events} live={!terminal} />
        </div>

        <div>
          <div className="card">
            <div className="card-title">最终输出与验证证据</div>
            {run.result?.final_answer && (
              <>
                <div className="small muted" style={{ marginBottom: 4 }}>
                  最终回复
                </div>
                <div className="tl-pre" style={{ marginTop: 0 }}>
                  {run.result.final_answer}
                </div>
              </>
            )}
            {verification && (
              <div style={{ marginTop: 10 }}>
                <div className="small muted" style={{ marginBottom: 4 }}>
                  自动验证 · {verification.passed ? '通过' : '未通过'} · exit {verification.exit_code ?? '—'} · 耗时{' '}
                  {fmtDuration(verification.duration_ms)}
                </div>
                {verification.output && <div className="pre">{verification.output}</div>}
              </div>
            )}
            {diff && (
              <details style={{ marginTop: 10 }} open>
                <summary className="small muted" style={{ cursor: 'pointer' }}>
                  代码变更 Diff
                </summary>
                <pre className="pre" style={{ marginTop: 6 }}>
                  {diff}
                </pre>
              </details>
            )}
            {!run.result && (
              <div className="empty">
                {terminal ? '没有输出记录' : '任务执行完成后，这里会展示最终回复、自动验证输出与代码变更 diff。'}
              </div>
            )}
          </div>

          {planSteps.length > 0 && (
            <div className="card">
              <div className="card-title">
                <span>任务计划（Plan）</span>
                <span className="card-subtitle">{planRevision ? `版本 ${planRevision}` : '已记录'}</span>
              </div>
              {planSteps.map((st: any, idx: number) => (
                <div key={idx} className="plan-row">
                  <span className={`plan-mark ${st.status}`}>{st.status === 'done' ? '✓' : st.status === 'in_progress' ? '◐' : '○'}</span>
                  <span style={{ fontWeight: st.status === 'in_progress' ? 600 : 400 }}>{st.title}</span>
                  <span className="faint small">{st.status}</span>
                </div>
              ))}
            </div>
          )}

          <div className="card">
            <div className="card-title">
              <span>检查点与续跑</span>
              <span className="card-subtitle">PostgreSQL 持久化运行态</span>
            </div>
            {checkpoints.length === 0 ? (
              <div className="empty">暂无检查点</div>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Step</th>
                      <th>消息数</th>
                      <th>累计 Token</th>
                      <th>已修改文件</th>
                      <th>保存时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {checkpoints.map((cp) => (
                      <tr key={cp.step_index}>
                        <td>{cp.step_index}</td>
                        <td>{cp.messages}</td>
                        <td>{fmtNum(cp.total_tokens)}</td>
                        <td className="small">
                          {cp.modified_files?.length ? cp.modified_files.join(', ') : '—'}
                          {cp.last_verification_passed === false && (
                            <span className="badge badge-danger badge-plain" style={{ marginLeft: 6 }}>
                              验证失败续跑
                            </span>
                          )}
                        </td>
                        <td className="small muted">{fmtTime(cp.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-title">
              <span>Token 账本</span>
              <span className="card-subtitle">Kafka 独立消费组异步落库</span>
            </div>
            {tokens.length === 0 ? (
              <div className="empty">暂无 Token 记录</div>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Step</th>
                      <th>模型</th>
                      <th>Prompt</th>
                      <th>Completion</th>
                      <th>Total</th>
                      <th>延迟</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tokens.map((t, idx) => (
                      <tr key={idx}>
                        <td>{t.step}</td>
                        <td className="small">{t.model}</td>
                        <td>{fmtNum(t.prompt_tokens)}</td>
                        <td>{fmtNum(t.completion_tokens)}</td>
                        <td>{fmtNum(t.total_tokens)}</td>
                        <td>{fmtDuration(t.latency_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-title">LLM Judge 分层评估</div>
            {!latestJudge ? (
              <div className="small muted">
                单测通过率是确定性的第一层评估；第二层由独立 LLM Judge 从正确性、回归安全性、解释质量三个维度打分。
              </div>
            ) : (
              <div>
                <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 8 }}>
                  <span style={{ fontSize: 26, fontWeight: 700 }}>{latestJudge.score.toFixed(1)}</span>
                  <span className="small muted">/ 5 · {latestJudge.judge_provider}/{latestJudge.judge_model}</span>
                </div>
                {Object.entries(latestJudge.dimensions || {}).map(([key, value]) => (
                  <div key={key} className="bar-row">
                    <span>{key}</span>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{
                          width: `${(Number(value) / 5) * 100}%`,
                          background: key === 'regression_safety' ? '#3b82f6' : key === 'explanation_quality' ? '#8b5cf6' : '#16a37b',
                        }}
                      />
                    </div>
                    <span style={{ textAlign: 'right' }}>{Number(value).toFixed(1)}</span>
                  </div>
                ))}
                {latestJudge.comment && <div className="small muted" style={{ marginTop: 6 }}>{latestJudge.comment}</div>}
              </div>
            )}
          </div>

          <div className="card">
            <details>
              <summary className="card-title" style={{ cursor: 'pointer', marginBottom: 0 }}>
                运行配置
              </summary>
              <pre className="pre" style={{ marginTop: 10 }}>
                {JSON.stringify(run.config, null, 2)}
              </pre>
            </details>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={confirmCancel}
        title="取消任务"
        message={`确认取消任务「${run.task_title || run.task_id || run.id.slice(0, 8)}」？\n\n引擎会在当前步骤边界停止并保留检查点，之后可以从检查点续跑。`}
        confirmLabel="确认取消"
        danger
        busy={busy === 'cancel'}
        onCancel={() => {
          if (busy === null) setConfirmCancel(false)
        }}
        onConfirm={() => {
          void doAction('cancel', async () => {
            await api.cancelRun(run.id)
            setConfirmCancel(false)
            setActionInfo('已发送取消请求，引擎将在当前步骤边界停止。')
            setReloadNonce((n) => n + 1)
          })
        }}
      />
    </div>
  )
}
