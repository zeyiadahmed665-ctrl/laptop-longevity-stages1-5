// One shared status -> color system. Colors only reflect the status
// the backend already returned (ok / warn / crit) or the real scan
// stage state. No thresholds or calculations live here.
export const STATUS = {
  crit:      { label: 'CRITICAL', text: 'text-red-300',     bar: 'bg-red-400',     ring: '#f87171', badge: 'border-red-500/40 bg-red-500/10 text-red-300',       glow: 'status-critical' },
  warn:      { label: 'WARNING',  text: 'text-orange-300',  bar: 'bg-orange-400',  ring: '#fb923c', badge: 'border-orange-500/40 bg-orange-500/10 text-orange-300', glow: 'status-warning' },
  ok:        { label: 'HEALTHY',  text: 'text-emerald-300', bar: 'bg-emerald-400', ring: '#34d399', badge: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300', glow: '' },
  info:      { label: 'INFO',     text: 'text-sky-300',     bar: 'bg-sky-400',     ring: '#38bdf8', badge: 'border-sky-500/30 bg-sky-500/10 text-sky-300',       glow: '' },
  running:   { label: 'RUNNING',  text: 'text-sky-300',     bar: 'bg-sky-400',     ring: '#38bdf8', badge: 'border-sky-500/30 bg-sky-500/10 text-sky-300',       glow: '' },
  completed: { label: 'DONE',     text: 'text-emerald-300', bar: 'bg-emerald-400', ring: '#34d399', badge: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300', glow: '' },
  unavailable:{ label: 'UNAVAILABLE', text: 'text-amber-300', bar: 'bg-amber-400', ring: '#fbbf24', badge: 'border-amber-500/40 bg-amber-500/10 text-amber-300', glow: '' },
  failed:    { label: 'FAILED',   text: 'text-red-300',     bar: 'bg-red-400',     ring: '#f87171', badge: 'border-red-500/40 bg-red-500/10 text-red-300',       glow: 'status-critical' },
  waiting:   { label: 'WAITING',  text: 'text-slate-400',   bar: 'bg-slate-500',   ring: '#64748b', badge: 'border-slate-500/30 bg-slate-500/10 text-slate-400', glow: '' },
}

export function statusStyle(status) {
  return STATUS[status] || STATUS.info
}
