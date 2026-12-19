import { useEffect, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Download, Loader2, Lightbulb, Wrench } from 'lucide-react'
import { fetchAnalysis, exportReport } from '../api.js'
import { loadCurrentScan, normalizeScan } from '../scanReport.js'
import { reportStore } from '../reportsDb.js'
import { statusStyle } from '../status.js'
import HardwareRows from '../components/HardwareRows.jsx'

// Health Report reads the SAME latest saved canonical scan as Dashboard
// and Full Scan. Insights/recommendations come only from measured values;
// unsupported lifespan predictions are never shown.
const COMPONENTS = [
  { key: 'cpu', label: 'CPU' },
  { key: 'ram', label: 'RAM' },
  { key: 'storage', label: 'Storage' },
  { key: 'battery', label: 'Battery' },
  { key: 'gpu', label: 'GPU' },
]

const kindBadge = {
  measured: 'border-emerald-500/40 text-emerald-300',
  estimated: 'border-amber-500/40 text-amber-300',
  unavailable: 'border-slate-600 text-slate-400',
}

export default function HealthReport() {
  const { t, tb, lang } = useLang()
  const [state, setState] = useState({ status: 'loading' })
  const [exporting, setExporting] = useState(false)
  const [history, setHistory] = useState([])
  useEffect(() => { reportStore().list().then((rows) => setHistory(rows.map((r) => ({
    id: r.id, kind: r.kind, createdAt: r.createdAt,
    score: normalizeScan(r.payload, r.kind, r.createdAt)?.health?.score ?? null,
  })))).catch(() => setHistory([])) }, [])
  function exportCsv() {
    const rows = [['date', 'kind', 'overall_health_score'],
      ...history.map((h) => [new Date(h.createdAt).toISOString(), h.kind, h.score ?? ''])]
    const blob = new Blob([rows.map((r) => r.join(',')).join('\n')], { type: 'text/csv' })
    const url = URL.createObjectURL(blob); const a = document.createElement('a')
    a.href = url; a.download = 'laptop-longevity-history.csv'; a.click(); URL.revokeObjectURL(url)
  }
  const [exportMsg, setExportMsg] = useState(null)

  useEffect(() => {
    loadCurrentScan(fetchAnalysis)
      .then(({ scan, record, source }) => setState({ status: 'ready', scan, record, source }))
      .catch(() => setState({ status: 'ready', scan: null, source: 'none' }))
  }, [])

  const scan = state.scan
  const pick = (o) => (o ? o[lang] || o.en : '')

  async function onExport() {
    if (!scan) return
    setExporting(true); setExportMsg(null)
    try {
      // Server export (charts/tables) when the raw local-agent analysis is
      // complete; otherwise export the canonical report locally — this
      // works on the public website and offline.
      const raw = scan.raw
      let payload
      if (raw && ['cards', 'risks', 'evidence', 'curve', 'model'].every((k) => k in raw)) {
        payload = await exportReport(raw, lang)
      } else {
        const { raw: _raw, ...canonical } = scan
        payload = canonical
      }
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = 'laptop-longevity-report.json'; a.click()
      URL.revokeObjectURL(url)
      setExportMsg(t('Report exported: laptop-longevity-report.json'))
    } catch {
      setExportMsg(t('Export failed.'))
    }
    setExporting(false)
  }

  const score = scan?.health?.score ?? null

  return (
    <div>
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">{t('Your Laptop Health Report')}</h1>
          <p className="mt-1 text-[15px] text-slate-400">{t('Detailed analysis and personalized recommendations')}</p>
          {scan && (
            <p className="mt-1 text-[13px] text-slate-500">
              {t(scan.kind)}
              {scan.scannedAt ? ` · ${new Date(scan.scannedAt).toLocaleString(lang === 'ar' ? 'ar-EG' : 'en-GB')}` : ''}
              {' · '}{t('kept privately on this device')}
            </p>
          )}
        </div>
        <button
          onClick={onExport}
          disabled={!scan || exporting}
          className="flex items-center gap-2 rounded-lg border border-[#2a4a75] px-4 py-2.5 text-[14px] font-medium text-slate-100 transition-colors hover:bg-white/5 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-sky-400"
        >
          {exporting ? <Loader2 size={17} className="animate-spin" /> : <Download size={17} />}
          {t('Export Report')}
        </button>
      </div>

      {state.status === 'loading' && <p className="mt-8 text-slate-400">{t('Analyzing your laptop…')}</p>}
      {state.status === 'ready' && !scan && (
        <div className="card mt-8 p-5 text-[14.5px] text-slate-300">
          <p>{t('No local report yet. Run a scan on the Full Scan page and your report will be kept here on your device.')}</p>
        </div>
      )}
      {exportMsg && <p className="mt-4 text-[14px] text-slate-300">{exportMsg}</p>}

      {scan && (
        <>
          <div className="mt-7 flex flex-wrap items-stretch gap-5">
            <div className="card flex w-64 flex-col items-center justify-center p-6 text-center">
              <div className="relative h-40 w-40">
                <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90">
                  <circle cx="60" cy="60" r="52" fill="none" stroke="#1b2f4d" strokeWidth="9" />
                  <circle cx="60" cy="60" r="52" fill="none" stroke={statusStyle(scan.health.status).ring} strokeWidth="9"
                    strokeLinecap="round" strokeDasharray="326"
                    strokeDashoffset={score != null ? 326 - (326 * score) / 100 : 326} />
                </svg>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-3xl font-semibold">{score != null ? `${score}%` : '—'}</span>
                  <span className="text-[12px] text-slate-400">{t('Overall Health')}</span>
                </div>
              </div>
              <span className={`mt-4 rounded-full border px-3 py-1 text-[13px] font-semibold ${statusStyle(scan.health.status).badge}`}>
                {t(statusStyle(scan.health.status).label)}
              </span>
              <p className="mt-3 text-[12.5px] leading-relaxed text-slate-500">{pick(scan.health.explanation)}</p>
            </div>

            <div className="card min-w-72 flex-1 p-6">
              <h2 className="mb-4 text-[16px] font-semibold">{t('Component Status')}</h2>
              <div className="flex flex-col gap-4">
                {COMPONENTS.map(({ key, label }) => {
                  const c = scan.components[key]
                  return (
                    <div key={key} className="flex items-center gap-4">
                      <span className="w-20 text-[14px] text-slate-300">{t(label)}</span>
                      <div className="h-2 flex-1 rounded-full bg-[#1b2f4d]">
                        {c?.score != null && (
                          <div className={`bar-anim h-full rounded-full ${statusStyle(c.status).bar}`}
                            style={{ width: `${Math.min(100, Math.max(0, c.score))}%` }} />
                        )}
                      </div>
                      <span className="w-56 text-right text-[13px] text-slate-400">
                        {c?.score != null
                          ? `${t('Score')} ${c.score}/100 · ${t(c.kind)} · ${t(c.category || 'capacity')}`
                          : c?.value ? `${c.value} · ${t(c.kind)}` : t('Unavailable')}
                      </span>
                    </div>
                  )
                })}
              </div>
              <ul className="mt-4 space-y-1 text-[12.5px] text-slate-500">
                {COMPONENTS.map(({ key, label }) => scan.components[key]?.basis && (
                  <li key={key}><b className="text-slate-400">{t(label)}:</b> {pick(scan.components[key].basis)}</li>
                ))}
              </ul>
              <p className="mt-4 text-[13px] text-slate-500">
                {t('Measured data')}: {scan.measuredPct ?? '—'}% · {t('Confidence')}: {t(scan.confidence)}
              </p>
              {scan.unavailable?.length > 0 && (
                <p className="mt-2 text-[13px] text-slate-500">
                  {t('Unavailable in this scan')}: {scan.unavailable.map((u) =>
                    scan.unavailableReasons?.[u] ? `${u} (${scan.unavailableReasons[u]})` : u).join(' · ')}
                </p>
              )}
            </div>
          </div>

          <div className="mt-5 grid grid-cols-2 gap-5 max-lg:grid-cols-1">
            <div className="card p-6">
              <h2 className="mb-3 flex items-center gap-2 text-[16px] font-semibold">
                <Lightbulb size={18} className="text-amber-300" /> {t('Key Insights')}
              </h2>
              <ul className="flex flex-col gap-2.5 text-[14px] text-slate-300">
                {scan.insights.map((r, i) => (
                  <li key={i} className="fade-in">
                    <span className={`me-2 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusStyle(r.sev).badge}`}>{t(statusStyle(r.sev).label)}</span>
                    {pick(r)}
                  </li>
                ))}
                {(scan.legacyRisks || []).map((r, i) => (
                  <li key={`legacy-${i}`} className="fade-in">
                    <span className={`me-2 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusStyle(r.sev).badge}`}>{t(statusStyle(r.sev).label)}</span>
                    {tb(r.name)} — {tb(r.why)}
                  </li>
                ))}
                {!scan.insights.length && !(scan.legacyRisks || []).length &&
                  <li>{t('No measured problems found in this scan.')}</li>}
              </ul>
            </div>
            <div className="card p-6">
              <h2 className="mb-3 flex items-center gap-2 text-[16px] font-semibold">
                <Wrench size={18} className="text-sky-400" /> {t('Recommendations')}
              </h2>
              <ul className="flex flex-col gap-2.5 text-[14px] text-slate-300">
                {scan.recommendations.map((a, i) => <li key={i}>{pick(a)}</li>)}
                {(scan.legacyActions || []).map((a) => (
                  <li key={a.id}><b className="text-slate-100">{tb(a.title)}</b> — {tb(a.detail)}</li>
                ))}
                {!scan.recommendations.length && !(scan.legacyActions || []).length &&
                  <li>{t('No recommendations from measured data.')}</li>}
              </ul>
            </div>
          </div>

          <HardwareRows scan={scan} />
          <div className="card mt-5 p-6">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-[16px] font-semibold">{t('Scan history & trend (this device)')}</h2>
              <button onClick={exportCsv} disabled={!history.length}
                className="rounded-lg border border-[#2a4a75] px-3 py-1.5 text-[13px] disabled:opacity-50">{t('Export CSV')}</button>
            </div>
            {history.length ? (
              <ul className="space-y-1.5 text-[13.5px] text-slate-300">
                {history.map((h) => (
                  <li key={h.id} className="flex flex-wrap gap-2">
                    <span className="text-slate-400">{new Date(h.createdAt).toLocaleString(lang === 'ar' ? 'ar-EG' : 'en-GB')}</span>
                    <span>{t(h.kind)}</span>
                    <b>{h.score != null ? `${h.score}%` : t('Unavailable')}</b>
                  </li>))}
              </ul>) : <p className="text-[13.5px] text-slate-400">{t('No saved reports yet. Run a scan and it will be kept here.')}</p>}
          </div>
          {(scan.fields || []).length > 0 && (
            <div className="card mt-5 p-6">
              <h2 className="mb-3 text-[16px] font-semibold">{t('Scan evidence')}</h2>
              <ul className="space-y-1.5 text-[13.5px] text-slate-300">
                {scan.fields.map((f, i) => (
                  <li key={i} className="flex flex-wrap items-center gap-2">
                    <span className="min-w-44 text-slate-400">{t(f.key)}</span>
                    <b>{f.value ?? t('Unavailable')}</b>
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${kindBadge[f.kind] || kindBadge.unavailable}`}>{t(f.kind)}</span>
                    {f.note && <span className="text-[12px] text-slate-500">{t(f.note)}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  )
}
