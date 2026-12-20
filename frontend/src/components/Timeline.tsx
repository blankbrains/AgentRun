import { useMemo, useState } from 'react'
import type { TraceEvent } from '../types'
import { fmtNum, fmtDuration, fmtTime, statusLabel } from '../utils'

type Category = 'all' | 'llm' | 'tool' | 'verify' | 'context' | 'checkpoint' | 'harness' | 'system'

const CHIPS: { key: Category; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'llm', label: 'LLM 决策' },
  { key: 'tool', label: '工具调用' },
  { key: 'context', label: '上下文' },
  { key: 'checkpoint', label: '检查点' },
  { key: 'verify', label: '自动验证' },
  { key: 'harness', label: 'Harness 治理' },
  { key: 'system', label: '系统' },
]

function categoryOf(type: string): Category {
  if (type === 'llm.response' || type === 'llm.retry' || type === 'llm.delta') return 'llm'
  if (type === 'tool.call' || type === 'tool.result') return 'tool'
  if (type === 'verification.result') return 'verify'
  if (type === 'context.built' || type === 'context.overflow_retry') return 'context'
  if (type === 'checkpoint.saved') return 'checkpoint'
  if (
    type === 'memory.retrieved' ||
    type === 'memory.written' ||
    type === 'plan.updated' ||
    type === 'guard.tool_loop' ||
    type === 'approval.requested' ||
    type === 'approval.resolved' ||
    type === 'circuit_breaker.tripped'
  )
    return 'harness'
  if (type === 'progress.clean_state_failed' || type === 'git.committed') return 'harness'
  if (type === 'subagent.finished') return 'llm'
  return 'system'
}

function dotClass(type: string): string {
  switch (categoryOf(type)) {
    case 'llm':
      return 'tl-dot'
    case 'tool':
      return 'tl-dot tool'
    case 'verify':
      return 'tl-dot verify'
    case 'context':
      return 'tl-dot ctx'
    case 'harness':
      return 'tl-dot ctx'
    default:
      return 'tl-dot sys'
  }
}

function shortArgs(args: any): string {
  try {
    return JSON.stringify(args ?? {}, null, 2)
  } catch {
    return String(args)
  }
}

interface TimelineEntry {
  key: string
  event: TraceEvent
  mergedCount: number
}

// Streaming deltas arrive as many small SSE-only events (one per coalesced
// flush). For display we fold consecutive deltas of the same step+kind into a
// single entry so the timeline does not turn into a wall of fragments.
function collapseDeltas(events: TraceEvent[]): TimelineEntry[] {
  const out: TimelineEntry[] = []
  for (const ev of events) {
    const prev = out[out.length - 1]
    if (
      ev.type === 'llm.delta' &&
      prev &&
      prev.event.type === 'llm.delta' &&
      prev.event.payload?.step === ev.payload?.step &&
      prev.event.payload?.kind === ev.payload?.kind
    ) {
      const prevText = String(prev.event.payload?.text || '')
      const nextText = String(ev.payload?.text || '')
      prev.event = {
        ...ev,
        event_id: prev.event.event_id,
        seq: prev.event.seq,
        payload: {
          ...ev.payload,
          text: (prevText + nextText).slice(-12000),
        },
      }
      prev.mergedCount += 1
      continue
    }
    out.push({ key: ev.event_id || `${ev.seq}-${out.length}`, event: ev, mergedCount: 1 })
  }
  return out
}

export function Timeline({ events, live }: { events: TraceEvent[]; live?: boolean }) {
  const [filter, setFilter] = useState<Category>('all')
  const visible = useMemo(() => {
    const filtered = filter === 'all' ? events : events.filter((e) => categoryOf(e.type) === filter)
    const sorted = [...filtered].sort((a, b) => {
      // Stream-only events (llm.delta) carry seq=0; order by timestamp so they
      // interleave with persisted events instead of sorting ahead of them.
      if (a.ts && b.ts && a.ts !== b.ts) return a.ts < b.ts ? -1 : 1
      return (a.seq || 0) - (b.seq || 0)
    })
    return collapseDeltas(sorted)
  }, [events, filter])
  const counts = useMemo(() => {
    const map: Record<string, number> = { all: events.length }
    for (const e of events) {
      const c = categoryOf(e.type)
      map[c] = (map[c] || 0) + 1
    }
    return map
  }, [events])

  if (events.length === 0) {
    return (
      <div className="empty">
        {live ? '正在等待执行事件…' : '暂无执行轨迹，任务开始后这里会实时显示 LLM 决策、工具调用、验证与检查点。'}
      </div>
    )
  }

  return (
    <div>
      <div className="filter-chips">
        {CHIPS.map((chip) => (
          <button
            key={chip.key}
            className={`chip ${filter === chip.key ? 'active' : ''}`}
            onClick={() => setFilter(chip.key)}
          >
            {chip.label} {counts[chip.key] ? `· ${counts[chip.key]}` : ''}
          </button>
        ))}
      </div>
      <div className="timeline">
        {visible.map((entry) => (
          <div key={entry.key}>{renderEvent(entry.event, entry.mergedCount)}</div>
        ))}
      </div>
    </div>
  )
}

function renderEvent(ev: TraceEvent, mergedCount = 1) {
  const p = ev.payload || {}
  const time = fmtTime(ev.ts)
  switch (ev.type) {
    case 'run.started':
      return (
        <div className="tl-item compact">
          <div className="tl-dot sys">▶</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>{p.resumed ? '从检查点续跑' : '任务开始执行'}</span>
              <span className="tl-meta">
                <span>Step {p.step ?? 0}</span>
                <span>{p.provider}/{p.model}</span>
                {p.replay_mode && <span>回放模式：{p.replay_mode}</span>}
                <span>{time}</span>
              </span>
            </div>
          </div>
        </div>
      )
    case 'context.built': {
      const stats = p.stats || {}
      const reduced = stats.before_tokens !== stats.after_tokens
      const actions: string[] = stats.actions || []
      return (
        <div className="tl-item compact">
          <div className="tl-dot ctx">C</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                上下文构建 · Step {p.step ?? '—'}{' '}
                {stats.strategy === 'naive' ? <span className="badge badge-muted badge-plain">naive</span> : null}
              </span>
              <span className="tl-meta">
                <span>
                  {fmtNum(stats.before_tokens)} → {fmtNum(stats.after_tokens)} / 预算 {fmtNum(stats.budget_tokens)} tokens
                </span>
                {stats.truncated_tool_outputs > 0 && <span>裁剪 {stats.truncated_tool_outputs}</span>}
                {stats.reclaimed_rounds > 0 && <span>回收 {stats.reclaimed_rounds} 轮</span>}
                {stats.memory_items > 0 && <span>长期记忆 {stats.memory_items} 条</span>}
                {stats.overflow_after && <span style={{ color: 'var(--danger)' }}>超出预算</span>}
                <span>{time}</span>
              </span>
            </div>
            {reduced && (
              <div className="small muted" style={{ marginTop: 4 }}>
                {actions.filter((a) => !a.startsWith('context within budget')).join('；')}
              </div>
            )}
          </div>
        </div>
      )
    }
    case 'context.compacted': {
      return (
        <div className="tl-item">
          <div className="tl-dot verify">C</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>上下文模型摘要压缩 · 折叠 {p.dropped_rounds} 个旧轮次</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            {p.summary_preview ? <div className="tl-pre">{p.summary_preview}</div> : null}
          </div>
        </div>
      )
    }
    case 'context.overflow_retry':
      return (
        <div className="tl-item">
          <div className="tl-dot fail">!</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>上下文超限 → 强制深度压缩重试</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              {p.action}：{String(p.error || '').slice(0, 300)}
            </div>
          </div>
        </div>
      )
    case 'llm.response': {
      const usage = p.usage || {}
      const toolCalls: any[] = p.tool_calls || []
      return (
        <div className="tl-item">
          <div className="tl-dot">L</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                LLM 决策 · Step {p.step}
                {toolCalls.length > 0 ? (
                  <span className="badge badge-purple badge-plain" style={{ marginLeft: 8 }}>
                    请求 {toolCalls.length} 个工具
                  </span>
                ) : (
                  <span className="badge badge-info badge-plain" style={{ marginLeft: 8 }}>
                    最终回复候选
                  </span>
                )}
              </span>
              <span className="tl-meta">
                <span>{p.model}</span>
                <span>耗时 {fmtDuration(p.latency_ms)}</span>
                <span>
                  tokens {fmtNum(usage.prompt_tokens)} → {fmtNum(usage.completion_tokens)}（共 {fmtNum(usage.total_tokens)}）
                </span>
                <span>{time}</span>
              </span>
            </div>
            {p.content && <div className="tl-content">{p.content}</div>}
            {p.reasoning_content && (
              <details style={{ marginTop: 6 }}>
                <summary className="small muted" style={{ cursor: 'pointer' }}>
                  思考过程（reasoning_content）
                </summary>
                <div className="tl-pre">{p.reasoning_content}</div>
              </details>
            )}
            {toolCalls.map((call: any) => (
              <div key={call.id} className="tl-pre">
                {call.name}({shortArgs(call.arguments)})
                {call.parse_error && <div style={{ color: 'var(--danger)' }}>参数解析失败：{call.parse_error}</div>}
              </div>
            ))}
          </div>
        </div>
      )
    }
    case 'llm.delta':
      return (
        <div className="tl-item">
          <div className="tl-dot">…</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                流式增量 · Step {p.step}
                {mergedCount > 1 && (
                  <span className="badge badge-muted badge-plain" style={{ marginLeft: 6 }}>
                    已合并 {mergedCount} 段
                  </span>
                )}
              </span>
              <span className="tl-meta">
                <span>{p.kind === 'reasoning' ? '思考' : '回复'}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="tl-content" style={{ whiteSpace: 'pre-wrap' }}>{p.text}</div>
          </div>
        </div>
      )
    case 'subagent.finished':
      return (
        <div className="tl-item">
          <div className={`tl-dot ${p.ok ? 'ctx' : 'fail'}`}>{p.ok ? 'S' : '!'}</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                子 Agent 完成 ·{' '}
                {p.ok ? (
                  <span style={{ color: 'var(--success)' }}>成功</span>
                ) : (
                  <span style={{ color: 'var(--danger)' }}>失败</span>
                )}
                <span className="badge badge-purple badge-plain" style={{ marginLeft: 6 }}>
                  独立上下文 · 只读工具
                </span>
              </span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{p.steps} 步子循环</span>
                <span>{fmtNum(p.tokens)} tokens</span>
                <span>{time}</span>
              </span>
            </div>
            {p.task && <div className="small muted" style={{ marginTop: 4 }}>任务：{p.task}</div>}
            {p.summary_preview && <div className="tl-pre">{p.summary_preview}</div>}
          </div>
        </div>
      )
    case 'progress.clean_state_failed':
      return (
        <div className="tl-item">
          <div className="tl-dot fail">P</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>长周期进度检查未通过 · 阻止任务结束</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>{p.reason || 'AGENTRUN_PROGRESS.md 不满足 clean-state 条件'}</div>
            {Array.isArray(p.progress?.blockers) && p.progress.blockers.length > 0 && (
              <div className="tl-pre">blockers: {p.progress.blockers.join('；')}</div>
            )}
          </div>
        </div>
      )
    case 'git.committed':
      return (
        <div className="tl-item compact">
          <div className={`tl-dot ${p.ok ? 'ok' : 'fail'}`}>G</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                {p.committed ? 'Git 提交成功' : p.ok ? 'Git 无改动' : 'Git 提交失败'}
                {p.commit && <span className="mono" style={{ marginLeft: 8 }}>{String(p.commit).slice(0, 10)}</span>}
              </span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                {Array.isArray(p.changed_files) && <span>{p.changed_files.length} 个文件</span>}
                <span>{time}</span>
              </span>
            </div>
            {p.message && <div className="small muted" style={{ marginTop: 3 }}>{p.message}</div>}
            {p.error && <div className="small" style={{ color: 'var(--danger)', marginTop: 3 }}>{p.error}</div>}
          </div>
        </div>
      )
    case 'llm.retry':
      return (
        <div className="tl-item">
          <div className="tl-dot fail">↻</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                重试熔断保护 · LLM 请求重试 {p.attempt}/{p.max_retries}
              </span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{p.error_type}</span>
                <span>退避 {fmtDuration(p.delay_ms)}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              {p.message}
            </div>
          </div>
        </div>
      )
    case 'circuit_breaker.tripped':
      return (
        <div className="tl-item">
          <div className="tl-dot fail">!</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>重试熔断触发：连续 {p.consecutive_failures} 次工具基础设施失败（阈值 {p.threshold}）</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="tl-pre">{p.last_error}</div>
          </div>
        </div>
      )
    case 'tool.call':
      return (
        <div className="tl-item compact">
          <div className="tl-dot tool">T</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                调用工具 <span className="mono">{p.tool_name}</span>
                {p.replayed && (
                  <span className="badge badge-muted badge-plain" style={{ marginLeft: 6 }}>
                    快照回放
                  </span>
                )}
              </span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="tl-pre">{shortArgs(p.arguments)}</div>
          </div>
        </div>
      )
    case 'tool.result':
      return (
        <div className="tl-item">
          <div className={`tl-dot ${p.is_error ? 'fail' : 'tool'}`}>{p.is_error ? '!' : 'T'}</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                工具返回 · <span className="mono">{p.tool_name}</span>{' '}
                {p.is_error ? (
                  <span className="badge badge-danger badge-plain">执行出错</span>
                ) : (
                  <span className="badge badge-success badge-plain">成功</span>
                )}
                {p.replayed && (
                  <span className="badge badge-muted badge-plain" style={{ marginLeft: 6 }}>
                    快照回放
                  </span>
                )}
              </span>
              <span className="tl-meta">
                <span>耗时 {fmtDuration(p.duration_ms)}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="tl-pre">{p.content || '(empty)'}</div>
          </div>
        </div>
      )
    case 'checkpoint.saved':
      return (
        <div className="tl-item compact">
          <div className="tl-dot ok">K</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>检查点已保存 · Step {p.step}</span>
              <span className="tl-meta">
                <span>{p.messages} 条消息</span>
                <span>累计 {fmtNum(p.tokens?.total_tokens)} tokens</span>
                <span>{time}</span>
              </span>
            </div>
          </div>
        </div>
      )
    case 'plan.updated': {
      const steps: any[] = p.steps || []
      return (
        <div className="tl-item">
          <div className="tl-dot ctx">P</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>任务计划更新 · 版本 {p.revision}</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{steps.filter((st) => st.status === 'done').length}/{steps.length} 已完成</span>
                <span>{time}</span>
              </span>
            </div>
            <div style={{ marginTop: 6 }}>
              {steps.map((st, idx) => (
                <div key={idx} className="plan-row">
                  <span className={`plan-mark ${st.status}`}>{st.status === 'done' ? '✓' : st.status === 'in_progress' ? '◐' : '○'}</span>
                  <span style={{ fontWeight: st.status === 'in_progress' ? 600 : 400 }}>{st.title}</span>
                  <span className="faint small">{st.status}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )
    }
    case 'memory.retrieved': {
      const items: any[] = p.items || []
      return (
        <div className="tl-item compact">
          <div className="tl-dot ctx">M</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>长期记忆召回 · {items.length} 条（{p.scope || '—'}）</span>
              <span className="tl-meta">
                <span>注入约 {p.tokens} tokens</span>
                <span>{time}</span>
              </span>
            </div>
            {items.length > 0 && (
              <div className="tl-pre">
                {items
                  .map((it: any, idx: number) => `${idx + 1}. [${it.kind} ${Number(it.confidence).toFixed(2)}] ${it.content}`)
                  .join('\n')}
              </div>
            )}
          </div>
        </div>
      )
    }
    case 'memory.written':
      return (
        <div className="tl-item compact">
          <div className="tl-dot ok">M</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>沉淀长期记忆 · {p.kind}（{p.scope}）</span>
              <span className="tl-meta">
                <span>置信度 {Number(p.confidence).toFixed(2)}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="small muted" style={{ marginTop: 3 }}>{p.content}</div>
          </div>
        </div>
      )
    case 'guard.tool_loop':
      return (
        <div className="tl-item">
          <div className="tl-dot fail">!</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                重复调用守卫拦截 · <span className="mono">{p.tool_name}</span> 已重复 {p.repeat_count} 次（累计拦截 {p.loop_blocks} 次）
              </span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            <div className="tl-pre">{shortArgs(p.arguments)}</div>
          </div>
        </div>
      )
    case 'approval.requested': {
      const calls: any[] = p.tool_calls || []
      return (
        <div className="tl-item">
          <div className="tl-dot verify">A</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>等待人工审批 · {calls.length} 个工具调用被门控</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            {calls.map((c: any) => (
              <div key={c.id} className="tl-pre">
                {c.risk ? `[${c.risk}] ` : ''}
                {c.name}({shortArgs(c.arguments)})
                {c.preview ? `\n${c.preview}` : ''}
              </div>
            ))}
          </div>
        </div>
      )
    }
    case 'approval.expired': {
      return (
        <div className="tl-item">
          <div className="tl-dot fail">!</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>审批超时 · 已自动拒绝并取消任务</span>
              <span className="tl-meta">
                <span>{time}</span>
              </span>
            </div>
            <div className="tl-pre">{p.message || 'approval was not provided before the timeout'}</div>
          </div>
        </div>
      )
    }
    case 'approval.resolved': {
      const decisions: any[] = p.decisions || []
      return (
        <div className="tl-item">
          <div className="tl-dot verify">A</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>人工审批结果 · 已恢复执行</span>
              <span className="tl-meta">
                <span>Step {p.step}</span>
                <span>{time}</span>
              </span>
            </div>
            <div style={{ marginTop: 4 }}>
              {decisions.map((d: any) => (
                <div key={d.tool_call_id} className="small" style={{ marginTop: 2 }}>
                  <span className={`badge ${d.decision === 'approved' ? 'badge-success' : 'badge-danger'} badge-plain`}>
                    {d.decision === 'approved' ? '批准' : '拒绝'}
                  </span>{' '}
                  <span className="mono">{d.tool_name}</span>
                  {d.comment ? <span className="muted"> · {d.comment}</span> : null}
                </div>
              ))}
            </div>
          </div>
        </div>
      )
    }
    case 'verification.result':
      return (
        <div className="tl-item">
          <div className={`tl-dot ${p.passed ? 'ok' : 'fail'}`}>{p.passed ? '✓' : '✕'}</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>
                自动验证 · 第 {p.attempt} 次 ·{' '}
                {p.passed ? (
                  <span style={{ color: 'var(--success)' }}>通过</span>
                ) : (
                  <span style={{ color: 'var(--danger)' }}>未通过</span>
                )}
                {p.replayed && (
                  <span className="badge badge-muted badge-plain" style={{ marginLeft: 6 }}>
                    回放结果
                  </span>
                )}
              </span>
              <span className="tl-meta">
                <span className="mono">{p.command}</span>
                <span>exit {p.exit_code ?? '—'}</span>
                <span>耗时 {fmtDuration(p.duration_ms)}</span>
                <span>{time}</span>
              </span>
            </div>
            {p.output && <div className="tl-pre">{p.output}</div>}
          </div>
        </div>
      )
    case 'run.finished':
    case 'run.failed':
    case 'run.cancelled':
      return (
        <div className="tl-item compact">
          <div className={`tl-dot ${p.status === 'succeeded' ? 'ok' : p.status === 'failed' ? 'fail' : 'sys'}`}>
            {p.status === 'succeeded' ? '✓' : p.status === 'failed' ? '✕' : '■'}
          </div>
          <div className="tl-body">
            <div className="tl-head">
              <span>任务结束 · {statusLabel(p.status)}{p.status === 'failed' ? ` · ${p.failure_reason}` : ''}</span>
              <span className="tl-meta">
                <span>{p.steps} 步</span>
                <span>{fmtNum(p.tokens?.total_tokens)} tokens</span>
                <span>{fmtDuration(p.duration_ms)}</span>
                <span>{time}</span>
              </span>
            </div>
          </div>
        </div>
      )
    default:
      return (
        <div className="tl-item compact">
          <div className="tl-dot sys">·</div>
          <div className="tl-body">
            <div className="tl-head">
              <span>{ev.type}</span>
              <span className="tl-meta">{time}</span>
            </div>
          </div>
        </div>
      )
  }
}
