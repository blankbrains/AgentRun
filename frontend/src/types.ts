export interface ProviderInfo {
  name: string
  type: string
  display_name: string
  model: string
  base_url: string
  chat_path: string
  context_window: number
  max_output_tokens: number
  supports_tools: boolean
  pass_reasoning_content: boolean
  requires_api_key: boolean
  api_key_configured: boolean
  rate_limit: { rpm: number; tpm: number; window_seconds: number }
  pricing: { input_per_million: number; output_per_million: number }
  timeout_seconds: number
  is_default: boolean
  is_judge_default: boolean
}

export interface ProvidersResponse {
  items: ProviderInfo[]
  default: string
  judge_default: string
}

export interface ProviderHealthItem {
  provider: string
  state: 'open' | 'closed'
  consecutive_failures: number
  threshold: number
  retry_in_seconds: number
  total_failures: number
  total_successes: number
  last_error: string | null
  last_change_at: string | null
  probe?: {
    provider: string
    ok: boolean
    status: number | null
    latency_ms: number
    detail: string
  }
}

export interface ProviderHealthResponse {
  items: ProviderHealthItem[]
  default: string
}

export interface RunSummary {
  id: string
  task_id: string | null
  task_title: string | null
  created_by?: string | null
  provider: string
  model: string | null
  status: string
  current_step: number
  failure_reason: string | null
  total_tokens: number
  total_prompt_tokens: number
  total_completion_tokens: number
  duration_ms: number | null
  verification_passed: boolean | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
  replay_of_run_id: string | null
  replay_mode: string | null
  resume_count: number
}

export interface Judgement {
  id: number
  run_id: string
  layer: string
  judge_provider: string
  judge_model: string
  score: number
  dimensions: Record<string, number>
  comment: string | null
  raw: Record<string, unknown> | null
  created_at: string | null
}

export interface RunDetail extends Omit<RunSummary, 'current_step'> {
  task_type: string
  current_step: number
  error: string | null
  total_llm_latency_ms: number
  config: Record<string, any>
  prompt: string | null
  result: Record<string, any> | null
  cancel_requested_at: string | null
  heartbeat_at: string | null
  judgements?: Judgement[]
  dispatched?: boolean
  cancel_requested?: boolean
}

export interface TraceEvent {
  id?: number
  event_id: string
  run_id: string
  seq: number
  type: string
  ts: string
  payload: Record<string, any>
}

export interface TokenUsageRow {
  id?: number
  run_id?: string
  step: number
  provider: string
  model: string
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  latency_ms: number
  created_at?: string | null
}

export interface BenchmarkTask {
  id: string
  title: string
  category: string
  difficulty: string
  issue: string
  test_command: string
  tags: string[]
  timeout_seconds: number
  repo_files: number
  fail_to_pass_count: number
}

export interface BenchmarkTasksResponse {
  items: BenchmarkTask[]
  total: number
  categories: Record<string, number>
}

export interface ExperimentSummary {
  total: number
  completed: number
  passed: number
  pass_rate: number
  pass_rate_completed: number
  avg_tokens: number
  total_tokens: number
  avg_duration_ms: number
  avg_judge_score: number | null
  judged: number
  failure_breakdown: Record<string, number>
  status: string
  progress: number
}

export interface ExperimentItem {
  task_id: string
  run_id: string
  task_title: string | null
  status: string
  passed: boolean
  failure_reason: string | null
  total_tokens: number
  total_prompt_tokens: number
  total_completion_tokens: number
  duration_ms: number | null
  current_step: number
  verification_passed: boolean | null
  judge_score: number | null
  error: string | null
}

export interface ExperimentReport {
  id: string
  name: string
  description: string | null
  provider: string
  model: string | null
  config: Record<string, any>
  created_at: string | null
  summary: ExperimentSummary
  items?: ExperimentItem[]
  failure_breakdown: Record<string, number>
  dispatched?: number
}

export interface ExperimentCompareResponse {
  a: ExperimentReport
  b: ExperimentReport
  delta: {
    pass_rate_delta: number | null
    pass_rate_completed_delta: number | null
    avg_tokens_delta: number
    avg_tokens_delta_pct: number | null
    avg_duration_ms_delta: number
    avg_judge_score_delta: number | null
  }
  items: {
    task_id: string
    task_title: string | null
    a: ExperimentItem | null
    b: ExperimentItem | null
  }[]
}

export interface OverviewStats {
  total_runs: number
  by_status: Record<string, number>
  running: number
  queued: number
  succeeded: number
  failed: number
  cancelled: number
  passed: number
  pass_rate: number
  avg_tokens: number
  total_tokens: number
  avg_duration_ms: number
}

export interface MetaInfo {
  app: string
  version: string
  default_provider: string
  judge_provider: string
  default_run_config: Record<string, any>
  tool_names: string[]
  event_types: string[]
  auth_require_roles?: boolean
  approval_require_separate_actor?: boolean
  run_statuses?: string[]
}

export interface MemoryItem {
  id: string
  scope: string
  kind: string
  content: string
  keywords: string[]
  confidence: number
  source_run_id: string | null
  source_task_id: string | null
  active: boolean
  hit_count: number
  last_hit_at: string | null
  created_at: string | null
}

export interface RunApprovalInfo {
  id: number
  run_id: string
  tool_call_id: string
  tool_name: string
  decision: string
  comment: string | null
  actor?: string | null
  actor_role?: string | null
  risk?: string | null
  created_at: string | null
}

export interface HarnessProfileInfo {
  name: string
  display_name: string
  description: string
  kind: string
  tools: string[]
  read_only_tools: string[]
  plan_tool: boolean
  verification: boolean
  memory: Record<string, any>
  approval: Record<string, any>
  permissions: Record<string, any>[]
  protected_paths: string[] | null
  mcp_tools?: string[]
  loop_guard: Record<string, any>
  parallelism: Record<string, any>
  prompt_preset: string
  provider?: string
  model?: string
  plugins: string[]
  metadata: Record<string, any>
  resolved?: Record<string, any>
}

export interface PendingApprovalItem {
  run_id: string
  task_id: string | null
  task_title: string | null
  project_id: string
  created_by: string
  harness_profile: string
  step: number
  waiting_since: string | null
  gated_tool_calls: {
    id: string
    name: string
    arguments: Record<string, any>
    risk: string
    preview: string
  }[]
  decided_ids: string[]
  fully_decided: boolean
}

export interface PendingApprovalsResponse {
  items: PendingApprovalItem[]
  total: number
}

export interface ProjectQuotaInfo {
  project_id: string
  limits: {
    max_concurrent_runs: number
    max_runs_per_hour: number
    monthly_cost_usd: number
  }
  usage: {
    active_runs: number
    runs_last_hour: number
    month_cost_usd: number
  }
  override?: Record<string, any> | null
}

export interface HarnessProfilesResponse {
  default: string
  profiles: HarnessProfileInfo[]
}

export interface CustomTaskInfo {
  id: string
  title: string
  category: string
  difficulty: string
  issue: string
  test_command: string
  tags: string[]
  source: string
  workspace_type: string
  has_verification: boolean
}

export interface CustomTasksResponse {
  items: CustomTaskInfo[]
  total: number
}
