interface Props {
  value?: string | null;
}

const BADGE_CLASS: Record<string, string> = {
  completed: 'badge-ok',
  connected: 'badge-info',
  interested: 'badge-ok',
  callback_scheduled: 'badge-accent',
  sent: 'badge-ok',
  running: 'badge-ok',
  dialing: 'badge-accent',
  in_progress: 'badge-accent',
  queued: 'badge',
  paused: 'badge-warn',
  pending_approval: 'badge-warn',
  not_connected: 'badge-warn',
  not_interested: 'badge',
  technical_glitch: 'badge-danger',
  do_not_call: 'badge-danger',
  failed: 'badge-danger',
  stopped: 'badge-danger',
  cancelled: 'badge',
};

export function StatusBadge({ value }: Props) {
  const raw = value || 'pending';
  const cls = BADGE_CLASS[raw] || 'badge';
  const label = raw.replace(/_/g, ' ');
  return <span className={`badge ${cls}`}>{label}</span>;
}

