import { useEffect, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Cpu, MemoryStick, HardDrive, BatteryCharging, Zap } from 'lucide-react'
import { fetchLocal, fetchAnalysis, detectVisitor } from '../api.js'
import { reportStore } from '../reportsDb.js'
import { statusStyle } from '../status.js'

// Dashboard wired to real backend data:
// - /api/local   -> live CPU %, battery %, free storage %
// - /api/analyze -> overall health score and component cards
// Missing sensors show {t('Unavailable')}. Nothing is faked.
export default function Dashboard({ onSelect }) {
  const { t, tb } = useLang()
  const [state, setState] = useState({ status: 'loading' })
  const [visitor, setVisitor] = useState(null)
  const [latestLocal, setLatestLocal] = useState(null)

  async function load() {
    setState({ status: 'loading' })
    try {
      const [local, analysis] = await Promise.all([fetchLocal(), fetchAnalysis()])
      setState({ status: 'ready', local, analysis })
    } catch {
      setState({ status: 'error' })
    }
  }

  useEffect(() => {
    load()
    // Public website: identify the visitor's device (never the server's)
    // and restore their latest locally-saved report.
    detectVisitor().then(setVisitor).catch(() => {})
    reportStore().latest().then(setLatestLocal).catch(() => {})
  }, [])

  const { local, analysis } = state
  const live = local?.live || {}
  const ramCard = analysis?.cards?.find((c) => c.key === 'ram')
  const score = typeof analysis?.score === 'number' ? Math.round(analysis.score) : null

  const batteryHealth = analysis?.cards?.find((c) => c.key === 'battery')?.health_percent ?? null
  const cards = [
    {
      label: 'CPU Usage', status: analysis?.cards?.find((c) => c.key === 'cpu')?.status, Icon: Cpu,
      value: live.cpu_percent != null ? `${live.cpu_percent}%` : null,
      pct: live.cpu_percent,
      note: live.cpu_freq_ghz ? `${live.cpu_freq_ghz} GHz now` : t('Sensor unavailable'),
    },
    {
      label: 'RAM', status: analysis?.cards?.find((c) => c.key === 'ram')?.status, Icon: MemoryStick,
      value: ramCard?.value || (local?.ram_gb ? `${local.ram_gb} GB` : null),
      pct: ramCard?.score,
      note: tb(ramCard?.note) || t('Sensor unavailable'),
    },
    {
      label: 'Storage', status: analysis?.cards?.find((c) => c.key === 'ssd')?.status, Icon: HardDrive,
      value: local?.free_pct != null ? `${Math.round(100 - local.free_pct)}% used` : null,
      pct: local?.free_pct != null ? 100 - local.free_pct : null,
      note: local?.free_pct != null ? `${local.free_pct}% free` : t('Sensor unavailable'),
    },
    {
      // Charge (live.battery_percent) and Health (full/design) are separate values.
      label: 'Battery', status: analysis?.cards?.find((c) => c.key === 'battery')?.status, Icon: BatteryCharging,
      value: live.battery_percent != null ? `${live.battery_percent}% charge` : null,
      pct: live.battery_percent,
      note: [
        live.battery_percent != null ? (live.plugged ? t('Plugged in') : t('On battery')) : t('No battery detected'),
        batteryHealth != null ? `Health ${batteryHealth}%` : t('Health unavailable'),
      ].join(' · '),
    },
  ]

  return (
    <div>
      <div className="mb-8 flex items-start justify-between">
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">{t('Welcome back')}</h1>
          <p className="mt-1 text-[15px] text-slate-400">{t('Keep your laptop healthy and powerful')}</p>
        </div>
        <span className="flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-[13px] font-medium text-emerald-300">
          <span className="h-2 w-2 rounded-full bg-emerald-400" />
          {state.status === 'error' ? t('Public website') : t('Online')}
        </span>
      </div>

      {state.status === 'error' && (
        <div className="card mb-5 p-5 text-[14.5px] text-slate-300">
          {t('You are on the public website: we scan your device, never the server.')}
          {visitor && <> {t('Detected device')}: <b className="text-white">{visitor.visitor_os}</b>
            {visitor.cores ? ` · ${visitor.cores} ${t('logical cores')}` : ''}
            {visitor.memory_gb ? ` · ~${visitor.memory_gb} GB RAM (${t('estimated')})` : ''}
            {visitor.battery_percent != null ? ` · ${t('Battery')} ${visitor.battery_percent}% ${t('charge')}` : ''}.</>}
          {' '}{t('Run a preliminary browser scan or download the Full Scanner for the complete report.')}
          {latestLocal && <> {t('Your latest saved report')} ({t(latestLocal.kind)},{' '}
            {new Date(latestLocal.createdAt).toLocaleString()}) {t('is kept on this device.')}</>}
        </div>
      )}

      <div className="flex flex-wrap items-stretch gap-5">
        <div className="card flex w-72 flex-col items-center justify-center p-7 text-center">
          <div className="relative h-44 w-44">
            <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90">
              <circle cx="60" cy="60" r="52" fill="none" stroke="#1b2f4d" strokeWidth="9" />
              <circle cx="60" cy="60" r="52" fill="none" stroke={statusStyle(analysis?.status).ring} strokeWidth="9"
                strokeLinecap="round" strokeDasharray="326"
                strokeDashoffset={score != null ? 326 - (326 * score) / 100 : 326} />
            </svg>
            <div className="absolute inset-0 flex flex-col items-center justify-center">
              <span className="text-3xl font-semibold">
                {state.status === 'loading' ? '…' : score != null ? `${score}%` : '—'}
              </span>
              <span className="text-[12px] text-slate-400">{t('Health score')}</span>
            </div>
          </div>
          <p className="mt-4 text-[13.5px] text-slate-400">
            {state.status === 'loading'
              ? t('Reading your laptop…')
              : score != null
                ? `${t('Overall Health')}: ${t(statusStyle(analysis.status).label)}`
                : t('Health analysis unavailable')}
          </p>
        </div>

        <div className="grid min-w-72 flex-1 grid-cols-2 gap-5 max-lg:grid-cols-1">
          {cards.map(({ label, Icon, value, pct, note, status }) => { const st = statusStyle(status); return (
            <div key={label} className={`card fade-in p-5 ${st.glow}`}>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2.5 text-[13.5px] font-medium text-slate-400">
                  <Icon size={18} strokeWidth={1.9} className="text-sky-400" />
                  {t(label)}
                </span>
                {status
                  ? <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${st.badge}`}>{t(st.label)}</span>
                  : <span className="text-[13px] text-slate-500">{state.status === 'loading' ? t('Loading') : value ? t('Live') : t('Unavailable')}</span>}
              </div>
              <div className="mt-3 text-[28px] font-semibold leading-none">
                {state.status === 'loading' ? '…' : value || '—'}
              </div>
              <div className="mt-4 h-1.5 rounded-full bg-[#1b2f4d]">
                {pct != null && (
                  <div className={`bar-anim h-full rounded-full ${st.bar}`} style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
                )}
              </div>
              <div className="mt-2.5 text-[13px] text-slate-500">
                {state.status === 'loading' ? t('Reading sensor…') : note}
              </div>
            </div>
          )})}
        </div>
      </div>

      <div className="mt-8">
        <button
          onClick={() => onSelect('scan')}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white transition-colors hover:bg-blue-500 focus:outline-none focus:ring-2 focus:ring-sky-400"
        >
          <Zap size={18} />
          {t('Quick / Preliminary Device Check')}
        </button>
      </div>
    </div>
  )
}
