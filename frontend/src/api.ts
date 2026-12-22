import type {
  BenchmarkTask,
  BenchmarkTasksResponse,
  CustomTaskInfo,
  CustomTasksResponse,
  ExperimentCompareResponse,
  ExperimentReport,
  HarnessProfilesResponse,
  MemoryItem,
  Judgement,
  MetaInfo,
  OverviewStats,
  PendingApprovalsResponse,
  ProjectQuotaInfo,
  ProviderHealthResponse,
  ProvidersResponse,
  RunDetail,
  RunSummary,
  TraceEvent,
  TokenUsageRow,
} from './types'

const BASE = '/api/v1'
const TOKEN_KEY = 'agentrun_api_token'
const ROLES_KEY = 'agentrun_operator_roles'
const ACTOR_KEY = 'agentrun_operator_actor'
const PROJECT_KEY = 'agentrun_operator_project'

export const PROJECT_CHANGED_EVENT = 'agentrun:project-changed'

export function getApiToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

export function setApiToken(token: string): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* ignore storage errors */
  }
}

export function getOperatorActor(): string {
  try {
    return localStorage.getItem(ACTOR_KEY) || ''
  } catch {
    return ''
  }
}

export function setOperatorActor(actor: string): void {
  try {
    if (actor) localStorage.setItem(ACTOR_KEY, actor)
    else localStorage.removeItem(ACTOR_KEY)
  } catch {
    /* ignore storage errors */
  }
}

export function getOperatorRoles(): string {
  try {
    return localStorage.getItem(ROLES_KEY) || ''
  } catch {
    return ''
  }
}

export function setOperatorRoles(roles: string): void {
  try {
    if (roles) localStorage.setItem(ROLES_KEY, roles)
    else localStorage.removeItem(ROLES_KEY)
  } catch {
    /* ignore storage errors */
  }
}

export function getOperatorProject(): string {
  try {
    return localStorage.getItem(PROJECT_KEY) || ''
  } catch {
    return ''
  }
}

export function setOperatorProject(project: string): void {
  try {
    if (project) localStorage.setItem(PROJECT_KEY, project)
    else localStorage.removeItem(PROJECT_KEY)
  } catch {
    /* ignore storage errors */
  }
  try {
    window.dispatchEvent(new CustomEvent(PROJECT_CHANGED_EVENT))
  } catch {
    /* ignore environments without CustomEvent */
  }
}

function authHeaders(): Record<string, string> {
  const token = getApiToken()
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = `Bearer ${token}`
  // Only sent when an operator fills the field; normally a gateway injects it.
  const roles = getOperatorRoles()
  if (roles) headers['X-AgentRun-Roles'] = roles
  const actor = getOperatorActor()
  if (actor) headers['X-AgentRun-Actor'] = actor
  const project = getOperatorProject()
  if (project) headers['X-AgentRun-Project'] = project
  return headers
}

/** Turn a non-JSON / HTML error body (gateway 502 page etc.) into a short message. */
function friendlyError(status: number, rawText: string): string {
  const text = (rawText || '').trim()
  if (!text) return `请求失败 (${status})`
  const looksLikeHtml = text.startsWith('<') || /<html[\s>]/i.test(text)
  if (looksLikeHtml) {
    const title = text.match(/<title>([^<]*)<\/title>/i)?.[1]?.trim()
    const h1 = text.match(/<h1>([^<]*)<\/h1>/i)?.[1]?.trim()
    const brief = (h1 || title || '').replace(/\s+/g, ' ').slice(0, 80)
    if (status === 502 || status === 503 || status === 504) {
      return `后端服务暂时不可用（HTTP ${status}${brief ? ` · ${brief}` : ''}），请稍后重试`
    }
    return `服务返回了非预期响应（HTTP ${status}${brief ? ` · ${brief}` : ''}）`
  }
  return text.length > 300 ? `${text.slice(0, 300)}…` : text
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...authHeaders(),
    ...(init?.headers as Record<string, string> | undefined),
  }
  if (init?.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json'
  }
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers })
  } catch (err: any) {
    if (err?.name === 'AbortError') throw err
    throw new Error('无法连接后端服务，请检查服务是否运行或网络是否正常')
  }
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = { detail: text }
  }
  if (!res.ok) {
    const detail = data?.detail
    const message =
      typeof detail === 'string' && detail
        ? friendlyError(res.status, detail)
        : detail
          ? JSON.stringify(detail)
          : `请求失败 (${res.status})`
    throw new Error(message)
  }
  return data as T
}

export const api = {
  meta: () => http<MetaInfo>('/meta'),
  health: () => http<Record<string, any>>('/health'),
  overview: () => http<OverviewStats>('/stats/overview'),
  providers: () => http<ProvidersResponse>('/providers'),
  providersHealth: (probe = false) =>
    http<ProviderHealthResponse>(`/providers/health${probe ? '?probe=true' : ''}`),
  harnessProfiles: () => http<HarnessProfilesResponse>('/harness/profiles'),
  listTasks: () => http<CustomTasksResponse>('/tasks'),
  createTask: (payload: {
    id: string
    title?: string
    category?: string
    issue: string
    test_command?: string
    workspace?: Record<string, any>
    config?: Record<string, any>
  }) => http<CustomTaskInfo>('/tasks', { method: 'POST', body: JSON.stringify(payload) }),
  benchmarkTasks: (params?: { category?: string; search?: string }) => {
    const query = new URLSearchParams()
    if (params?.category) query.set('category', params.category)
    if (params?.search) query.set('search', params.search)
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return http<BenchmarkTasksResponse>(`/benchmarks/tasks${suffix}`)
  },
  benchmarkTask: (id: string) => http<BenchmarkTask>(`/benchmarks/tasks/${encodeURIComponent(id)}`),

  listRuns: (params?: { status?: string; provider?: string; q?: string; limit?: number; offset?: number }) => {
    const query = new URLSearchParams()
    if (params?.status) query.set('status', params.status)
    if (params?.provider) query.set('provider', params.provider)
    if (params?.q) query.set('q', params.q)
    if (params?.limit) query.set('limit', String(params.limit))
    if (params?.offset) query.set('offset', String(params.offset))
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return http<{ items: RunSummary[]; total: number; limit: number; offset: number }>(`/runs${suffix}`)
  },
  createRun: (payload: {
    task_id?: string
    task?: Record<string, any>
    provider?: string
    model?: string
    config?: Record<string, any>
    actor?: string
    roles?: string
  }) => {
    const { actor, roles, ...body } = payload
    const headers: Record<string, string> = {
      'Idempotency-Key': crypto.randomUUID ? crypto.randomUUID() : String(Date.now()),
    }
    if (roles) headers['X-AgentRun-Roles'] = roles
    if (actor) headers['X-AgentRun-Actor'] = actor
    return http<RunDetail>('/runs', {
      method: 'POST',
      body: JSON.stringify(body),
      headers,
    })
  },
  getRun: (id: string) => http<RunDetail>(`/runs/${id}`),
  getTrace: (id: string, params?: { after_id?: number; limit?: number }) => {
    const query = new URLSearchParams()
    if (params?.after_id !== undefined) query.set('after_id', String(params.after_id))
    if (params?.limit) query.set('limit', String(params.limit))
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return http<{
      run_id: string
      events: TraceEvent[]
      tokens: TokenUsageRow[]
      total_events: number
      last_id?: number | null
      has_more?: boolean
    }>(`/runs/${id}/trace${suffix}`)
  },
  getCheckpoints: (id: string) =>
    http<{ run_id: string; items: { step_index: number; created_at: string; messages: number; total_tokens: number; modified_files: string[]; last_verification_passed: boolean | null }[] }>(
      `/runs/${id}/checkpoints`,
    ),
  cancelRun: (id: string) => http<RunDetail>(`/runs/${id}/cancel`, { method: 'POST' }),
  resumeRun: (id: string) => http<RunDetail>(`/runs/${id}/resume`, { method: 'POST' }),
  replayRun: (id: string, payload: { mode: 'full' | 'tool_snapshot'; config?: Record<string, any> }) =>
    http<RunDetail>(`/runs/${id}/replay`, { method: 'POST', body: JSON.stringify(payload) }),
  judgeRun: (id: string, payload?: { provider?: string }) =>
    http<Judgement>(`/runs/${id}/judge`, { method: 'POST', body: JSON.stringify(payload ?? {}) }),
  getJudgements: (id: string) => http<{ items: Judgement[] }>(`/runs/${id}/judgements`),
  approveRun: (id: string, decision: 'approved' | 'rejected', comment?: string) =>
    http<RunDetail>(`/runs/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ decision, comment }),
    }),
  listMemories: (params?: { scope?: string; kind?: string; includeInactive?: boolean }) => {
    const query = new URLSearchParams()
    if (params?.scope) query.set('scope', params.scope)
    if (params?.kind) query.set('kind', params.kind)
    if (params?.includeInactive) query.set('include_inactive', 'true')
    const suffix = query.toString() ? `?${query.toString()}` : ''
    return http<{ items: MemoryItem[]; total: number }>(`/memories${suffix}`)
  },
  deleteMemory: (id: string) => http<{ ok: boolean; id: string }>(`/memories/${id}`, { method: 'DELETE' }),
  listPendingApprovals: (projectId?: string) =>
    http<PendingApprovalsResponse>(`/approvals/pending${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`),
  getProjectQuota: (projectId: string) =>
    http<ProjectQuotaInfo>(`/projects/${encodeURIComponent(projectId)}/quota`),
  setProjectQuota: (
    projectId: string,
    payload: { max_concurrent_runs?: number | null; max_runs_per_hour?: number | null; monthly_cost_usd?: number | null },
  ) =>
    http<ProjectQuotaInfo>(`/projects/${encodeURIComponent(projectId)}/quota`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  createExperiment: (payload: {
    name: string
    description?: string
    task_ids?: string[]
    limit?: number
    provider?: string
    model?: string
    config?: Record<string, any>
    judge_enabled?: boolean
  }) => http<ExperimentReport>('/experiments', { method: 'POST', body: JSON.stringify(payload) }),
  listExperiments: () => http<{ items: ExperimentReport[]; total: number }>('/experiments'),
  getExperiment: (id: string) => http<ExperimentReport>(`/experiments/${id}`),
  compareExperiments: (a: string, b: string) =>
    http<ExperimentCompareResponse>(`/experiments/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`),
}

export interface StreamHandlers {
  onSnapshot: (snapshot: { run: RunDetail; events: TraceEvent[]; tokens: TokenUsageRow[]; judgements: Judgement[] }) => void
  onEvent: (event: TraceEvent) => void
  onEnd: () => void
  onError?: (error: Error) => void
}

export async function streamRun(runId: string, handlers: StreamHandlers, signal: AbortSignal): Promise<void> {
  try {
    const res = await fetch(`${BASE}/runs/${runId}/stream`, {
      headers: { Accept: 'text/event-stream', ...authHeaders() },
      signal,
    })
    if (!res.ok || !res.body) {
      throw new Error(`SSE 连接失败 (${res.status})`)
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    let ended = false
    const dispatchBlock = (block: string) => {
      const lines = block.replace(/\r\n/g, '\n').split('\n')
      let eventType = 'message'
      const dataLines: string[] = []
      for (const line of lines) {
        if (line.startsWith('event:')) eventType = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
      }
      if (eventType === 'ping' || dataLines.length === 0) return
      let data: any
      try {
        data = JSON.parse(dataLines.join('\n'))
      } catch {
        return
      }
      if (eventType === 'snapshot') handlers.onSnapshot(data)
      else if (eventType === 'run_event') handlers.onEvent(data)
      else if (eventType === 'end') {
        ended = true
        handlers.onEnd()
      } else if (eventType === 'error') {
        handlers.onError?.(new Error(data?.detail || 'stream error'))
      }
    }
    while (!ended) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let index = buffer.indexOf('\n\n')
      while (index >= 0) {
        const block = buffer.slice(0, index)
        buffer = buffer.slice(index + 2)
        if (block.trim()) dispatchBlock(block)
        index = buffer.indexOf('\n\n')
        if (ended) break
      }
    }
    if (!ended) handlers.onEnd()
  } catch (error: any) {
    if (error?.name === 'AbortError') return
    handlers.onError?.(error instanceof Error ? error : new Error(String(error)))
  }
}
