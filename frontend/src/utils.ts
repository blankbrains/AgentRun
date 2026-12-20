export function fmtNum(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return Number(value).toLocaleString('en-US')
}

export function fmtCost(usd: number | null | undefined): string {
  if (usd === null || usd === undefined || Number.isNaN(Number(usd))) return '$0.00'
  const value = Number(usd)
  if (value === 0) return '$0.00'
  if (value < 0.01) return `$${value.toFixed(4)}`
  return `$${value.toFixed(2)}`
}

export function fmtDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1000) return `${ms}ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`
  const minutes = Math.floor(ms / 60_000)
  const seconds = Math.round((ms % 60_000) / 1000)
  return `${minutes}m ${seconds}s`
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}

export function fmtPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return '—'
  return `${(Number(value) * 100).toFixed(digits)}%`
}

export function fmtPctValue(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined) return '—'
  const sign = Number(value) > 0 ? '+' : ''
  return `${sign}${Number(value).toFixed(digits)}%`
}

export const STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  waiting_approval: '等待审批',
  succeeded: '成功',
  failed: '失败',
  cancelled: '已取消',
}

export const FAILURE_LABELS: Record<string, string> = {
  test_failed: '测试未通过',
  step_limit: '步数上限',
  context_overflow: '上下文超限',
  budget_exceeded: 'Token 预算耗尽',
  rate_limited: '限流等待超时',
  llm_error: 'LLM 调用失败',
  auth_error: '鉴权失败',
  invalid_request: '请求无效',
  provider_config: 'Provider 配置错误',
  sandbox_error: '沙箱/工具异常',
  circuit_breaker: '重试熔断',
  tool_loop: '重复调用守卫',
  approval_gate_error: '审批门控异常',
  approval_timeout: '审批超时自动拒绝',
  workspace_error: '工作区准备失败',
  timeout: '执行超时',
  internal_error: '内部错误',
  cancelled: '已取消',
  invalid_task: '任务不存在',
  replay_source_not_ready: '回放源未就绪',
  unknown: '未知原因',
}

export function statusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return STATUS_LABELS[status] || status
}

export function failureLabel(reason: string | null | undefined): string {
  if (!reason) return '—'
  return FAILURE_LABELS[reason] || reason
}

export function isTerminal(status: string | null | undefined): boolean {
  return status === 'succeeded' || status === 'failed' || status === 'cancelled'
}

export function parseJsonSafe(text: string): { ok: boolean; value?: Record<string, any>; error?: string } {
  if (!text.trim()) return { ok: true, value: undefined }
  try {
    const parsed = JSON.parse(text)
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ok: false, error: '配置必须是 JSON 对象' }
    }
    return { ok: true, value: parsed }
  } catch (error: any) {
    return { ok: false, error: `JSON 解析失败：${error?.message || error}` }
  }
}

export const CATEGORY_LABELS: Record<string, string> = {
  off_by_one: '边界条件',
  mutable_default: '可变默认参数',
  string_parsing: '字符串解析',
  falsy_check: '假值判断',
  data_grouping: '数据分组',
  pagination: '分页索引',
  boolean_logic: '布尔逻辑',
  file_io: '文件读写',
  error_handling: '异常处理',
  order_preservation: '顺序保持',
}

export function categoryLabel(category: string): string {
  return CATEGORY_LABELS[category] || category
}
