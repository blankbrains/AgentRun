import { failureLabel, statusLabel } from '../utils'

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const cls =
    status === 'succeeded'
      ? 'badge-success'
      : status === 'failed'
        ? 'badge-danger'
        : status === 'cancelled'
          ? 'badge-muted'
          : status === 'running'
            ? 'badge-info'
            : 'badge-warning'
  return <span className={`badge ${cls}`}>{statusLabel(status)}</span>
}

export function PassBadge({ run }: { run: { status: string; verification_passed?: boolean | null; failure_reason?: string | null } }) {
  if (run.verification_passed === true) return <span className="badge badge-success">通过</span>
  if (run.status === 'running' || run.status === 'queued') return <span className="badge badge-muted badge-plain">—</span>
  if (run.status === 'succeeded' && run.verification_passed === null)
    return <span className="badge badge-info">无验证</span>
  return (
    <span className="badge badge-danger" title={failureLabel(run.failure_reason)}>
      未通过
    </span>
  )
}
