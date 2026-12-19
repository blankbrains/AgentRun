import { useEffect, useState } from 'react'
import { api } from '../api'
import type { MetaInfo, ProviderInfo } from '../types'
import { fmtNum } from '../utils'

const CUSTOM_PROVIDER_SNIPPET = `# config/providers.yaml
profiles:
  my_endpoint:
    type: openai_compatible
    display_name: My OpenAI-style endpoint
    model: \${MY_MODEL:-my-model}
    base_url: \${MY_BASE_URL:-https://example.com/v1}
    api_key: \${MY_API_KEY:-}
    requires_api_key: true
    chat_path: /chat/completions
    headers: {}
    extra_body: {}
    context_window: 65536
    max_output_tokens: 4096
    supports_tools: true`

export function ProvidersPage() {
  const [providers, setProviders] = useState<ProviderInfo[]>([])
  const [meta, setMeta] = useState<MetaInfo | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([api.providers(), api.meta()])
      .then(([p, m]) => {
        setProviders(p.items)
        setMeta(m)
      })
      .catch((err: any) => setError(err?.message || String(err)))
  }, [])

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">模型 Provider 适配</h1>
          <p className="page-subtitle">
            统一内部消息 / 工具调用协议，适配所有 OpenAI 风格接口（DeepSeek、GLM、Qwen、vLLM、Ollama 等）与自定义端点
          </p>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        <div className="card-title">
          <span>已配置的 Provider Profiles</span>
          <span className="card-subtitle">密钥仅从环境变量读取，前端与日志不暴露</span>
        </div>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>名称</th>
                <th>类型</th>
                <th>模型</th>
                <th>Base URL</th>
                <th>上下文窗口</th>
                <th>最大输出</th>
                <th>RPM / TPM 滑窗</th>
                <th>密钥</th>
                <th>角色</th>
              </tr>
            </thead>
            <tbody>
              {providers.map((p) => (
                <tr key={p.name}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{p.name}</div>
                    <div className="small faint">{p.display_name}</div>
                  </td>
                  <td>
                    <span className="badge badge-purple badge-plain">{p.type}</span>
                  </td>
                  <td className="mono small">{p.model}</td>
                  <td className="mono small" style={{ maxWidth: 240, wordBreak: 'break-all' }}>
                    {p.base_url || '—'}
                  </td>
                  <td>{fmtNum(p.context_window)}</td>
                  <td>{fmtNum(p.max_output_tokens)}</td>
                  <td className="small">
                    {fmtNum(p.rate_limit.rpm)} / {fmtNum(p.rate_limit.tpm)}
                    <div className="faint">窗口 {p.rate_limit.window_seconds}s</div>
                  </td>
                  <td>
                    {p.api_key_configured ? (
                      <span className="badge badge-success badge-plain">已配置</span>
                    ) : (
                      <span className="badge badge-warning badge-plain">未配置</span>
                    )}
                  </td>
                  <td className="small">
                    {p.is_default && <span className="badge badge-info badge-plain">默认执行</span>}
                    {p.is_judge_default && (
                      <span className="badge badge-purple badge-plain" style={{ marginLeft: 4 }}>
                        默认 Judge
                      </span>
                    )}
                  </td>
                </tr>
              ))}
              {providers.length === 0 && (
                <tr>
                  <td colSpan={9} className="empty">
                    加载中…
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="two-col section-gap">
        <div className="card">
          <div className="card-title">
            <span>自定义 OpenAI 风格接口</span>
            <span className="card-subtitle">config/providers.yaml + 环境变量插值</span>
          </div>
          <div className="small muted" style={{ marginBottom: 8 }}>
            任意支持 /chat/completions + function calling 的端点只需增加一个 profile：通过 <span className="code-inline">base_url</span>、
            <span className="code-inline">chat_path</span>、<span className="code-inline">api_key</span>、<span className="code-inline">headers</span>、
            <span className="code-inline">extra_body</span> 适配；DeepSeek 的 <span className="code-inline">reasoning_content</span> 透传、GLM 等流式工具参数拼装差异已在适配层统一处理。
          </div>
          <pre className="pre pre-light">{CUSTOM_PROVIDER_SNIPPET}</pre>
        </div>
        <div>
          <div className="card">
            <div className="card-title">引擎内置 MCP 工具</div>
            <div className="actions-row">
              {(meta?.tool_names || []).map((name) => (
                <span key={name} className="badge badge-purple badge-plain mono">
                  {name}
                </span>
              ))}
            </div>
            <div className="small muted" style={{ marginTop: 10 }}>
              MCP Server 通过 Docker 沙箱执行命令；代理层统一做参数 Schema 校验、权限边界（拒绝危险命令 / 路径穿越）、超时控制与快照录制。
            </div>
          </div>
          <div className="card">
            <div className="card-title">事件类型与可观测性</div>
            <div className="actions-row">
              {(meta?.event_types || []).map((name) => (
                <span key={name} className="badge badge-muted badge-plain mono">
                  {name}
                </span>
              ))}
            </div>
            <div className="small muted" style={{ marginTop: 10 }}>
              执行事件实时发布到 Redis Pub/Sub 驱动 SSE；全链路轨迹与 Token 账本由独立 Kafka 消费组异步批量落库，不阻塞主链路。
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
