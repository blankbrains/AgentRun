import { BrowserRouter, Navigate, NavLink, Route, Routes } from 'react-router-dom'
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
  { to: '/benchmarks', label: 'Benchmark 任务集', end: false },
  { to: '/experiments', label: '对照实验与评估', end: false },
  { to: '/memories', label: '长期记忆与经验', end: false },
  { to: '/providers', label: '模型 Provider 适配', end: false },
]

export default function App() {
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
            <div>长周期 Agent 异步执行引擎</div>
            <div>FastAPI · Kafka · Redis · PostgreSQL</div>
            <div>Docker 沙箱 · MCP · SSE</div>
            <div style={{ marginTop: 6 }}>v0.1.0</div>
          </div>
        </aside>
        <main className="main">
          <Routes>
            <Route path="/" element={<RunsPage />} />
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
