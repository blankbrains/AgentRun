import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { RunCreateModal } from '../components/RunCreateModal'
import type { BenchmarkTask, HarnessProfileInfo, MetaInfo, ProviderInfo } from '../types'
import { categoryLabel, difficultyLabel } from '../utils'

const DIFFICULTY_META: { key: string; label: string; badge: string }[] = [
  { key: 'easy', label: '简单', badge: 'badge-success' },
  { key: 'medium', label: '中等', badge: 'badge-warning' },
  { key: 'hard', label: '困难', badge: 'badge-danger' },
]

export function BenchmarksPage() {
  const navigate = useNavigate()
  const [tasks, setTasks] = useState<BenchmarkTask[]>([])
  const [categories, setCategories] = useState<Record<string, number>>({})
  const [providers, setProviders] = useState<ProviderInfo[]>([])
  const [profiles, setProfiles] = useState<HarnessProfileInfo[]>([])
  const [meta, setMeta] = useState<MetaInfo | null>(null)
  const [search, setSearch] = useState('')
  const [activeCategory, setActiveCategory] = useState('all')
  const [activeDifficulty, setActiveDifficulty] = useState('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [runTaskId, setRunTaskId] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([
      api.benchmarkTasks(),
      api.providers(),
      api.harnessProfiles().catch(() => null),
      api.meta().catch(() => null),
    ])
      .then(([tasksRes, providersRes, profilesRes, metaRes]) => {
        setTasks(tasksRes.items)
        setCategories(tasksRes.categories)
        setProviders(providersRes.items)
        setProfiles(profilesRes?.profiles || [])
        setMeta(metaRes)
      })
      .catch((err: any) => setError(err?.message || String(err)))
      .finally(() => setLoading(false))
  }, [])

  const difficultyCounts = useMemo(() => {
    const counts: Record<string, number> = { easy: 0, medium: 0, hard: 0 }
    for (const task of tasks) counts[task.difficulty] = (counts[task.difficulty] || 0) + 1
    return counts
  }, [tasks])

  const filtered = useMemo(() => {
    const keyword = search.trim().toLowerCase()
    return tasks.filter((task) => {
      if (activeCategory !== 'all' && task.category !== activeCategory) return false
      if (activeDifficulty !== 'all' && task.difficulty !== activeDifficulty) return false
      if (!keyword) return true
      return (
        task.id.toLowerCase().includes(keyword) ||
        task.title.toLowerCase().includes(keyword) ||
        task.issue.toLowerCase().includes(keyword) ||
        task.category.toLowerCase().includes(keyword)
      )
    })
  }, [tasks, activeCategory, activeDifficulty, search])

  const total = tasks.length

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Benchmark 任务集</h1>
          <p className="page-subtitle">
            参考 SWE-bench 格式构建的离线 Python 排障任务：仓库快照 + Issue 描述 + 隐藏单测，按难度分为{' '}
            {difficultyCounts.easy} 简单（单文件缺陷）、{difficultyCounts.medium} 中等（双模块交互）、{difficultyCounts.hard} 困难（多模块算法与状态机）
          </p>
        </div>
      </div>

      {error && <div className="alert alert-danger">{error}</div>}

      <div className="card">
        <div className="form-inline" style={{ marginBottom: 12 }}>
          <div style={{ flex: 1, minWidth: 240 }}>
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索任务 ID、标题、类别或 Issue 内容…"
            />
          </div>
          <span className="small muted">
            当前显示 {filtered.length} / {total}
          </span>
        </div>
        <div className="filter-chips">
          <button
            className={`chip ${activeDifficulty === 'all' ? 'active' : ''}`}
            onClick={() => setActiveDifficulty('all')}
          >
            全部难度 · {total}
          </button>
          {DIFFICULTY_META.map((d) => (
            <button
              key={d.key}
              className={`chip ${activeDifficulty === d.key ? 'active' : ''}`}
              onClick={() => setActiveDifficulty(d.key)}
            >
              {d.label} · {difficultyCounts[d.key] || 0}
            </button>
          ))}
        </div>
        <div className="filter-chips filter-chips-sub">
          <button
            className={`chip ${activeCategory === 'all' ? 'active' : ''}`}
            onClick={() => setActiveCategory('all')}
          >
            全部类别 · {total}
          </button>
          {Object.entries(categories).map(([cat, count]) => (
            <button
              key={cat}
              className={`chip ${activeCategory === cat ? 'active' : ''}`}
              onClick={() => setActiveCategory(cat)}
            >
              {categoryLabel(cat)} · {count}
            </button>
          ))}
        </div>
        {loading ? (
          <div className="empty">加载任务集…</div>
        ) : filtered.length === 0 ? (
          <div className="empty">没有匹配的任务</div>
        ) : (
          <div className="task-list">
            {filtered.map((task) => {
              const meta = DIFFICULTY_META.find((d) => d.key === task.difficulty)
              return (
                <div key={task.id} className="task-card">
                  <div style={{ minWidth: 0 }}>
                    <div className="task-meta">
                      <span className="mono muted">{task.id}</span>
                      <span className="badge badge-info badge-plain">{categoryLabel(task.category)}</span>
                      <span className={`badge badge-plain ${meta?.badge || 'badge-muted'}`}>
                        {difficultyLabel(task.difficulty)}
                      </span>
                      <span className="badge badge-muted badge-plain">隐藏单测 {task.fail_to_pass_count} 项</span>
                      <span className="badge badge-muted badge-plain">测试命令 {task.test_command}</span>
                    </div>
                    <div style={{ fontWeight: 600, marginBottom: 4 }}>{task.title}</div>
                    <div className="task-issue" title={task.issue}>
                      {task.issue}
                    </div>
                  </div>
                  <button className="btn btn-primary btn-small" onClick={() => setRunTaskId(task.id)}>
                    运行此任务
                  </button>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <RunCreateModal
        open={runTaskId !== null}
        tasks={tasks}
        providers={providers}
        profiles={profiles}
        meta={meta}
        fixedTaskId={runTaskId || undefined}
        onClose={() => setRunTaskId(null)}
        onCreated={(run) => {
          setRunTaskId(null)
          navigate(`/runs/${run.id}`)
        }}
      />
    </div>
  )
}
