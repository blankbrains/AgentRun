interface DonutProps {
  byStatus: Record<string, number>
  total: number
}

const STATUS_META: { key: string; label: string; color: string }[] = [
  { key: 'succeeded', label: '成功', color: '#16a37b' },
  { key: 'failed', label: '失败', color: '#dc5a4f' },
  { key: 'cancelled', label: '已取消', color: '#94a3b8' },
  { key: 'running', label: '执行中', color: '#3056d3' },
  { key: 'waiting_approval', label: '等待审批', color: '#d18b1f' },
  { key: 'queued', label: '排队中', color: '#a5b4fc' },
]

export function StatusDonut({ byStatus, total }: DonutProps) {
  const size = 132
  const stroke = 18
  const radius = (size - stroke) / 2
  const circumference = 2 * Math.PI * radius
  const sum = STATUS_META.reduce((acc, s) => acc + (byStatus[s.key] || 0), 0)
  let offset = 0
  const segments = STATUS_META.filter((s) => (byStatus[s.key] || 0) > 0).map((s) => {
    const value = byStatus[s.key] || 0
    const fraction = sum > 0 ? value / sum : 0
    const seg = {
      ...s,
      value,
      dash: fraction * circumference,
      offset: offset,
    }
    offset += fraction * circumference
    return seg
  })
  return (
    <div className="donut-wrap">
      <div className="donut-chart" style={{ width: size, height: size }}>
        <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} role="img" aria-label="任务状态分布">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="#eef1f6"
            strokeWidth={stroke}
          />
          {segments.map((seg) => (
            <circle
              key={seg.key}
              cx={size / 2}
              cy={size / 2}
              r={radius}
              fill="none"
              stroke={seg.color}
              strokeWidth={stroke}
              strokeDasharray={`${seg.dash} ${circumference - seg.dash}`}
              strokeDashoffset={-seg.offset}
              transform={`rotate(-90 ${size / 2} ${size / 2})`}
              strokeLinecap="butt"
            >
              <title>
                {seg.label} {seg.value}
              </title>
            </circle>
          ))}
        </svg>
        <div className="donut-center">
          <div className="donut-total">{total}</div>
          <div className="donut-caption">任务总数</div>
        </div>
      </div>
      <div className="donut-legend">
        {STATUS_META.map((s) => {
          const value = byStatus[s.key] || 0
          const pct = sum > 0 ? Math.round((value / sum) * 100) : 0
          return (
            <div key={s.key} className={`legend-item ${value === 0 ? 'is-zero' : ''}`}>
              <span className="legend-dot" style={{ background: s.color }} />
              <span className="legend-label">{s.label}</span>
              <span className="legend-value">{value}</span>
              <span className="legend-pct">{pct}%</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

interface TrendProps {
  runs: { created_at: string | null; status: string }[]
  days?: number
}

function dayKey(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function RunTrendBars({ runs, days = 7 }: TrendProps) {
  const buckets: { key: string; label: string; succeeded: number; failed: number; other: number; total: number }[] = []
  const today = new Date()
  for (let i = days - 1; i >= 0; i -= 1) {
    const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - i)
    buckets.push({
      key: dayKey(d),
      label: `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`,
      succeeded: 0,
      failed: 0,
      other: 0,
      total: 0,
    })
  }
  const byKey = new Map(buckets.map((b) => [b.key, b]))
  for (const run of runs) {
    if (!run.created_at) continue
    const date = new Date(run.created_at)
    if (Number.isNaN(date.getTime())) continue
    const bucket = byKey.get(dayKey(date))
    if (!bucket) continue
    bucket.total += 1
    if (run.status === 'succeeded') bucket.succeeded += 1
    else if (run.status === 'failed') bucket.failed += 1
    else bucket.other += 1
  }
  const max = Math.max(...buckets.map((b) => b.total), 1)
  return (
    <div className="trend">
      {buckets.map((b) => {
        const height = Math.round((b.total / max) * 100)
        const seg = (n: number) => (b.total > 0 ? (n / b.total) * 100 : 0)
        return (
          <div key={b.key} className={`trend-col ${b.total === 0 ? 'is-empty' : ''}`} title={`${b.key}：共 ${b.total} 个任务（成功 ${b.succeeded} / 失败 ${b.failed} / 其他 ${b.other}）`}>
            <div className="trend-value">{b.total || ''}</div>
            <div className="trend-track">
              {b.total > 0 && (
                <div className="trend-bar" style={{ height: `${Math.max(height, 4)}%` }}>
                  {b.succeeded > 0 && <div style={{ height: `${seg(b.succeeded)}%`, background: '#16a37b' }} />}
                  {b.other > 0 && <div style={{ height: `${seg(b.other)}%`, background: '#94a3b8' }} />}
                  {b.failed > 0 && <div style={{ height: `${seg(b.failed)}%`, background: '#dc5a4f' }} />}
                </div>
              )}
            </div>
            <div className="trend-label">{b.label}</div>
          </div>
        )
      })}
      <div className="trend-legend">
        <span><i style={{ background: '#16a37b' }} />成功</span>
        <span><i style={{ background: '#94a3b8' }} />其他</span>
        <span><i style={{ background: '#dc5a4f' }} />失败</span>
      </div>
    </div>
  )
}
