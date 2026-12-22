import { useEffect, useState } from 'react'
import { BrowserRouter, Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { api, getApiToken, getOperatorActor, getOperatorProject, getOperatorRoles, setApiToken, setOperatorActor, setOperatorProject, setOperatorRoles } from './api'
import { NavIcon, type NavIconName } from './components/NavIcon'
import { ApprovalCenterPage } from './pages/ApprovalCenterPage'
import { BenchmarksPage } from './pages/BenchmarksPage'
import { ComparePage } from './pages/ComparePage'
import { ExperimentDetailPage } from './pages/ExperimentDetailPage'
import { ExperimentsPage } from './pages/ExperimentsPage'
import { MemoryPage } from './pages/MemoryPage'
import { ProvidersPage } from './pages/ProvidersPage'
import { RunDetailPage } from './pages/RunDetailPage'
import { RunsPage } from './pages/RunsPage'

const NAV_ITEMS: { to: string; label: string; icon: NavIconName; end: boolean }[] = [
  { to: '/', label: '任务总览', icon: 'runs', end: true },
  { to: '/approvals', label: '审批中心', icon: 'approvals', end: false },
  { to: '/benchmarks', label: 'Benchmark 任务集', icon: 'benchmarks', end: false },
  { to: '/experiments', label: '对照实验与评估', icon: 'experiments', end: false },
  { to: '/memories', label: '长期记忆与经验', icon: 'memories', end: false },
  { to: '/providers', label: '模型 Provider 适配', icon: 'providers', end: false },
]

export default function App() {
  const [token, setToken] = useState(() => getApiToken())
  const [roles, setRoles] = useState(() => getOperatorRoles())
  const [actor, setActor] = useState(() => getOperatorActor())
  const [project, setProject] = useState(() => getOperatorProject())
  const [requireRoles, setRequireRoles] = useState<boolean | null>(null)
  const [separateActor, setSeparateActor] = useState(false)
  const [version, setVersion] = useState('0.1.0')

  useEffect(() => {
    api
      .meta()
      .then((meta) => {
        setRequireRoles(Boolean(meta.auth_require_roles))
        setSeparateActor(Boolean(meta.approval_require_separate_actor))
        if (meta.version) setVersion(meta.version)
      })
      .catch(() => setRequireRoles(null))
  }, [])

  const updateToken = (value: string) => {
    setToken(value)
    setApiToken(value.trim())
  }

  const updateRoles = (value: string) => {
    setRoles(value)
    setOperatorRoles(value.trim())
  }

  const updateActor = (value: string) => {
    setActor(value)
    setOperatorActor(value.trim())
  }

  const updateProject = (value: string) => {
    setProject(value)
    setOperatorProject(value.trim())
  }

  const rolesMissing = requireRoles === true && !roles.trim()

  return (
    <BrowserRouter>
      <div className="app-shell">
        <aside className="sidebar">
          <div className="brand">
            <div className="brand-mark">AR</div>
            <div className="brand-text">
              <div className="brand-name">AgentRun</div>
              <div className="brand-tag">异步执行 · Harness 治理</div>
            </div>
          </div>
          <div className="nav-section">导航</div>
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
            >
              <NavIcon name={item.icon} />
              <span className="nav-label">{item.label}</span>
            </NavLink>
          ))}

          <details className="sidebar-auth">
            <summary className="auth-head">
              <span className="auth-title">操作者身份</span>
              <span className="auth-head-right">
                {requireRoles === true ? (
                  <span className={`auth-pill ${rolesMissing ? 'danger' : 'ok'}`}>
                    {rolesMissing ? '未配置角色' : '角色校验开启'}
                  </span>
                ) : requireRoles === false ? (
                  <span className="auth-pill ok">开放模式</span>
                ) : (
                  <span className="auth-pill">检测中</span>
                )}
                <span className="auth-caret" aria-hidden="true" />
              </span>
            </summary>
            <div className="auth-body">
              {requireRoles === true && rolesMissing && (
                <div className="auth-warn">服务端已开启角色校验，写操作需要填写角色，例如 admin 或 admin,approver</div>
              )}
              <label className="auth-label" htmlFor="ar-roles">
                角色
              </label>
              <input
                id="ar-roles"
                type="text"
                value={roles}
                onChange={(e) => updateRoles(e.target.value)}
                placeholder="admin,approver"
                aria-label="Operator Roles"
                className={`auth-input ${rolesMissing ? 'warn' : ''}`}
              />
              <label className="auth-label" htmlFor="ar-actor">
                操作者标识{separateActor ? '（审批需与提交人不同）' : ''}
              </label>
              <input
                id="ar-actor"
                type="text"
                value={actor}
                onChange={(e) => updateActor(e.target.value)}
                placeholder="例如 alice"
                aria-label="Operator Actor"
                className="auth-input"
              />
              <label className="auth-label" htmlFor="ar-project">
                项目 ID（留空使用 default）
              </label>
              <input
                id="ar-project"
                type="text"
                value={project}
                onChange={(e) => updateProject(e.target.value)}
                placeholder="default"
                aria-label="Operator Project"
                className="auth-input"
              />
              <label className="auth-label" htmlFor="ar-token">
                API Token（网关鉴权时可选）
              </label>
              <input
                id="ar-token"
                type="password"
                value={token}
                onChange={(e) => updateToken(e.target.value)}
                placeholder="Bearer token"
                aria-label="API Token"
                className="auth-input"
              />
            </div>
          </details>

          <div className="sidebar-footer">
            <div className="foot-line">长周期 Agent 异步执行引擎</div>
            <div>FastAPI · Kafka · Redis · PostgreSQL</div>
            <div>Docker 沙箱 · MCP · SSE</div>
            <div className="foot-version">v{version}</div>
          </div>
        </aside>
        <main className="main">
          <Routes>
            <Route path="/" element={<RunsPage />} />
            <Route path="/approvals" element={<ApprovalCenterPage />} />
            <Route path="/runs/:runId" element={<RunDetailPage />} />
            <Route path="/benchmarks" element={<BenchmarksPage />} />
            <Route path="/experiments" element={<ExperimentsPage />} />
            <Route path="/experiments/:experimentId" element={<ExperimentDetailPage />} />
            <Route path="/compare" element={<ComparePage />} />
            <Route path="/memories" element={<MemoryPage />} />
            <Route path="/providers" element={<ProvidersPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  )
}
