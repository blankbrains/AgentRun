import { useState } from 'react'
import { BrowserRouter, Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { getApiToken, getOperatorRoles, setApiToken, setOperatorRoles } from './api'
import { ApprovalCenterPage } from './pages/ApprovalCenterPage'
import { BenchmarksPage } from './pages/BenchmarksPage'
import { ComparePage } from './pages/ComparePage'
import { ExperimentDetailPage } from './pages/ExperimentDetailPage'
import { ExperimentsPage } from './pages/ExperimentsPage'
import { MemoryPage } from './pages/MemoryPage'
import { ProvidersPage } from './pages/ProvidersPage'
import { RunDetailPage } from './pages/RunDetailPage'
import { RunsPage } from './pages/RunsPage'

const NAV_ITEMS = [
  { to: '/', label: '任务总览', end: true },
  { to: '/approvals', label: '审批中心', end: false },
  { to: '/benchmarks', label: 'Benchmark 任务集', end: false },
  { to: '/experiments', label: '对照实验与评估', end: false },
  { to: '/memories', label: '长期记忆与经验', end: false },
  { to: '/providers', label: '模型 Provider 适配', end: false },
]

export default function App() {
  const [token, setToken] = useState(() => getApiToken())
  const [roles, setRoles] = useState(() => getOperatorRoles())

  const updateToken = (value: string) => {
    setToken(value)
    setApiToken(value.trim())
  }

  const updateRoles = (value: string) => {
    setRoles(value)
    setOperatorRoles(value.trim())
  }

  return (
    <BrowserRouter>
      <div className="app-shell">
        <aside className="sidebar">
          <div className="brand">
            <div className="brand-mark">AR</div>
            <div>
              <div className="brand-name">AgentRun</div>
              <div className="brand-tag">异步执行 · Harness 治理</div>
            </div>
          </div>
          <div className="nav-section">控制台</div>
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
            >
              <span className="nav-dot" />
              <span className="nav-label">{item.label}</span>
            </NavLink>
          ))}
          <div className="sidebar-footer">
            <div>API Token（服务端开启鉴权时填写）</div>
            <input
              type="password"
              value={token}
              onChange={(e) => updateToken(e.target.value)}
              placeholder="Bearer token"
              aria-label="API Token"
              style={{
                width: '100%',
                marginTop: 4,
                padding: '5px 8px',
                borderRadius: 6,
                border: '1px solid rgba(255,255,255,0.18)',
                background: 'rgba(255,255,255,0.06)',
                color: 'inherit',
                fontSize: 12,
              }}
            />
            <div style={{ marginTop: 8 }}>操作者角色（服务端开启角色校验时填写，如 admin）</div>
            <input
              type="text"
              value={roles}
              onChange={(e) => updateRoles(e.target.value)}
              placeholder="admin,approver"
              aria-label="Operator Roles"
              style={{
                width: '100%',
                marginTop: 4,
                padding: '5px 8px',
                borderRadius: 6,
                border: '1px solid rgba(255,255,255,0.18)',
                background: 'rgba(255,255,255,0.06)',
                color: 'inherit',
                fontSize: 12,
              }}
            />
            <div style={{ marginTop: 8 }}>长周期 Agent 异步执行引擎</div>
            <div>FastAPI · Kafka · Redis · PostgreSQL</div>
            <div>Docker 沙箱 · MCP · SSE</div>
            <div style={{ marginTop: 6 }}>v0.1.0</div>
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
