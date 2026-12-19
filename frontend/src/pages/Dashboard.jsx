import { useEffect, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Cpu, MemoryStick, HardDrive, BatteryCharging, Zap } from 'lucide-react'
import { fetchLocal, fetchAnalysis, detectVisitor, isLocalPage } from '../api.js'
import { loadCurrentScan } from '../scanReport.js'
import { statusStyle } from '../status.js'
import HardwareRows from '../components/HardwareRows.jsx'

// Dashboard reads the SAME latest saved canonical scan as Full Scan and
// Health Report (scanReport.js). Live agent readings (CPU %, charge) are
// supplementary only and never replace the saved scan's values/score.
export default function Dashboard({ onSelect }) {
  const { t, lang } = useLang()
  const [state, setState] = useState({ status: 'loading' })
  const [visitor, setVisitor] = useState(null)
  const [live, setLive] = useState(null)

  useEffect(() => {
    loadCurrentScan(fetchAnalysis)
      .then(({ scan, record, source }) => setState({ status: 'ready', scan, record, source }))
      .catch(() => setState({ status: 'ready', scan: null, source: 'none' }))
    detectVisitor().then(setVisitor).catch(() => {})
    if (isLocalPage()) fetchLocal().then((l) => setLive(l?.live || null)).catch(() => setLive(null))
  }, [])

  const scan = state.scan
  const c = scan?.components || {}
  const score = scan?.health?.score ?? null
  const pick = (o) => (o ? o[lang] || o.en : '')
  const cards = [
    {
      label: 'CPU', Icon: Cpu, comp: c.cpu,
      value: c.cpu?.value ? (c.cpu.model ? c.cpu.value : c.cpu.coresLogical ? `${c.cpu.coresLogical} ${t('cores')}` : c.cpu.value) : null,
      pct: c.cpu?.score ?? null,
      note: [pick(c.cpu?.basis) || t('Sensor unavailable'),
        live?.cpu_percent != null ? `${t('Live load now')}: ${live.cpu_percent}%` : null].filter(Boolean).join(' · '),
    },
    {
      label: 'RAM', Icon: MemoryStick, comp: c.ram,
      value: c.ram?.value || null, pct: c.ram?.score,
      note: pick(c.ram?.basis) || t('Sensor unavailable'),
    },
    {
      label: 'Storage', Icon: HardDrive, comp: c.storage,
      value: c.storage?.value || null,
      pct: c.storage?.score ?? c.storage?.capacityScore ?? null,
      note: pick(c.storage?.basis) || t('Sensor unavailable'),
    },
    {
      label: 'Battery', Icon: BatteryCharging, comp: c.battery,
      value: c.battery?.healthPercent != null
        ? `${c.battery.healthPercent}% ${t('Health')}`
        : c.battery?.chargePercent != null
          ? `${c.battery.chargePercent}% ${t('charge')}` : null,
      pct: c.battery?.score ?? c.battery?.healthPercent ?? null,
      note: [
        c.battery?.chargePercent != null
          ? `${c.battery.chargePercent}% ${t('charge')}` : t('No battery detected'),
        c.battery?.healthPercent != null ? `${t('Health')} ${c.battery.healthPercent}%` : t('Health unavailable'),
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
          {state.source === 'saved' ? t('Latest saved scan') : t('Public website')}
        </span>
      </div>

      <div className="card mb-5 p-5 text-[14.5px] text-slate-300">
        {scan ? (
          <>
            {t('Showing your latest scan')} ({t(scan.kind)}
            {scan.scannedAt ? ` · ${new Date(scan.scannedAt).toLocaleString(lang === 'ar' ? 'ar-EG' : 'en-GB')}` : ''})
            {' — '}{t('the same report used by Full Scan and Health Report, kept on this device.')}
            {scan.health.insufficient && <> {pick(scan.health.explanation)}</>}
          </>
        ) : (
          <>
            {t('You are on the public website: we scan your device, never the server.')}
            {visitor && <> {t('Detected device')}: <b className="text-white">{visitor.visitor_os}</b>
              {visitor.cores ? ` · ${visitor.cores} ${t('logical cores')}` : ''}
              {visitor.memory_gb ? ` · ~${visitor.memory_gb} GB RAM (${t('estimated')})` : ''}
              {visitor.battery_percent != null ? ` · ${t('Battery')} ${visitor.battery_percent}% ${t('charge')}` : ''}.</>}
            {' '}{t('Run a preliminary browser scan or download the Full Scanner for the complete report.')}
          </>
        )}
      </div>

      <div className="flex flex-wrap items-stretch gap-5">
        <div className="card flex w-72 flex-col items-center justify-center p-7 text-center">
          <div className="relative h-44 w-44">
            <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90">
              <circle cx="60" cy="60" r="52" fill="none" stroke="#1b2f4d" strokeWidth="9" />
              <circle cx="60" cy="60" r="52" fill="none" stroke={statusStyle(scan?.health?.status).ring} strokeWidth="9"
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
                ? `${t('Overall Health')}: ${t(statusStyle(scan.health.status).label)}`
                : t('Not enough measured data for a health score yet')}
          </p>
          {scan && (
            <p className="mt-2 text-[12px] text-slate-500">
              {t('Measured data')}: {scan.measuredPct ?? '—'}% · {t('Confidence')}: {t(scan.confidence)}
            </p>
          )}
        </div>

        <div className="grid min-w-72 flex-1 grid-cols-2 gap-5 max-lg:grid-cols-1">
          {cards.map(({ label, Icon, value, pct, note, comp }) => { const st = statusStyle(comp?.status); return (
            <div key={label} className={`card fade-in p-5 ${st.glow}`}>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2.5 text-[13.5px] font-medium text-slate-400">
                  <Icon size={18} strokeWidth={1.9} className="text-sky-400" />
                  {t(label)}
                </span>
                {comp?.score != null
                  ? <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${st.badge}`}>{t(st.label)} · {comp.score}/100</span>
                  : <span className="text-[13px] text-slate-500">{state.status === 'loading' ? t('Loading') : value ? t(comp?.kind || 'Live') : t('Unavailable')}</span>}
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

      {scan && <HardwareRows scan={scan} />}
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
