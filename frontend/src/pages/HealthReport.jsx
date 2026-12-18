import { useEffect, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Download, Loader2, Lightbulb, Wrench } from 'lucide-react'
import { fetchAnalysis, exportReport } from '../api.js'
import { reportStore } from '../reportsDb.js'
import { statusStyle } from '../status.js'

// Health Report page: everything shown comes from the real backend
// analysis. Insights = backend risks, Recommendations = backend actions.
const COMPONENTS = [
  { key: 'cpu', label: 'CPU' },
  { key: 'ram', label: 'RAM' },
  { key: 'ssd', label: 'Storage' },
  { key: 'battery', label: 'Battery' },
]

export default function HealthReport() {
  const { t, tb, lang } = useLang()
  const [state, setState] = useState({ status: 'loading' })
  const [localReport, setLocalReport] = useState(null)
  const [exporting, setExporting] = useState(false)
  const [exportMsg, setExportMsg] = useState(null)

  async function load() {
    setState({ status: 'loading' })
    try {
      setState({ status: 'ready', analysis: await fetchAnalysis() })
    } catch {
      // Public website: fall back to the visitor's latest locally-saved
      // report (their device, kept in IndexedDB) instead of an error.
      try { setLocalReport(await reportStore().latest()) } catch { /* none */ }
      setState({ status: 'error' })
    }
  }

  useEffect(() => { load() }, [])

  async function onExport() {
    setExporting(true)
    setExportMsg(null)
    try {
      const report = await exportReport(state.analysis, lang)
      const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'laptop-longevity-report.json'
      a.click()
      URL.revokeObjectURL(url)
      setExportMsg('Report exported: laptop-longevity-report.json')
    } catch {
      setExportMsg('Export failed. Make sure the local backend is running.')
    }
    setExporting(false)
  }

  const analysis = state.analysis
  const score = typeof analysis?.score === 'number' ? Math.round(analysis.score) : null
  const card = (key) => analysis?.cards?.find((c) => c.key === key)

  return (
    <div>
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">{t('Your Laptop Health Report')}</h1>
          <p className="mt-1 text-[15px] text-slate-400">{t('Detailed analysis and personalized recommendations')}</p>
        </div>
        <button
          onClick={onExport}
          disabled={state.status !== 'ready' || exporting}
          className="flex items-center gap-2 rounded-lg border border-[#2a4a75] px-4 py-2.5 text-[14px] font-medium text-slate-100 transition-colors hover:bg-white/5 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-sky-400"
        >
          {exporting ? <Loader2 size={17} className="animate-spin" /> : <Download size={17} />}
          Export Report
        </button>
      </div>

      {state.status === 'loading' && <p className="mt-8 text-slate-400">{t('Analyzing your laptop…')}</p>}
      {state.status === 'error' && (
        <div className="card mt-8 p-5 text-[14.5px] text-slate-300">
          {localReport ? (
            <>
              <p className="font-semibold text-white">{t('Your latest locally saved report')}</p>
              <p className="mt-1 text-slate-400">
                {t(localReport.kind)} · {new Date(localReport.createdAt).toLocaleString()}
                {' · '}{t('kept privately on this device')}
              </p>
              <pre className="mt-3 max-h-96 overflow-auto rounded-lg bg-slate-900/70 p-4 text-[12.5px] text-slate-300">
                {JSON.stringify(localReport.payload, null, 2)}
              </pre>
            </>
          ) : (
            <p>{t('No local report yet. Run a scan on the Full Scan page and your report will be kept here on your device.')}</p>
          )}
        </div>
      )}
      {exportMsg && <p className="mt-4 text-[14px] text-slate-300">{exportMsg}</p>}

      {state.status === 'ready' && (
        <>
          <div className="mt-7 flex flex-wrap items-stretch gap-5">
            <div className="card flex w-64 flex-col items-center justify-center p-6 text-center">
              <div className="relative h-40 w-40">
                <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90">
                  <circle cx="60" cy="60" r="52" fill="none" stroke="#1b2f4d" strokeWidth="9" />
                  <circle cx="60" cy="60" r="52" fill="none" stroke={statusStyle(analysis.status).ring} strokeWidth="9"
                    strokeLinecap="round" strokeDasharray="326"
                    strokeDashoffset={score != null ? 326 - (326 * score) / 100 : 326} />
                </svg>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-3xl font-semibold">{score != null ? `${score}%` : '—'}</span>
                  <span className="text-[12px] text-slate-400">{t('Overall Health')}</span>
                </div>
              </div>
              <span className={`mt-4 rounded-full border px-3 py-1 text-[13px] font-semibold ${statusStyle(analysis.status).badge}`}>
                {t(statusStyle(analysis.status).label)}
              </span>
            </div>

            <div className="card min-w-72 flex-1 p-6">
              <h2 className="mb-4 text-[16px] font-semibold">{t('Component Status')}</h2>
              <div className="flex flex-col gap-4">
                {COMPONENTS.map(({ key, label }) => {
                  const c = card(key)
                  return (
                    <div key={key} className="flex items-center gap-4">
                      <span className="w-20 text-[14px] text-slate-300">{t(label)}</span>
                      <div className="h-2 flex-1 rounded-full bg-[#1b2f4d]">
                        {c && (
                          <div className={`bar-anim h-full rounded-full ${statusStyle(c.status).bar}`}
                            style={{ width: `${Math.min(100, Math.max(0, c.score))}%` }} />
                        )}
                      </div>
                      <span className="w-44 text-right text-[13px] text-slate-400">
                        {c
                          ? key === 'battery' && c.health_percent != null
                            ? `Health ${c.health_percent}% · Score ${Math.round(c.score)}/100`
                            : `Score ${Math.round(c.score)}/100 · ${c.status}`
                          : t('Unavailable')}
                      </span>
                    </div>
                  )
                })}
              </div>
              <p className="mt-5 text-[13px] text-slate-500">
                {t('Measured data')}: {analysis.measured_pct}% · {t('Confidence')}: {analysis.confidence}%
              </p>
            </div>
          </div>

          <div className="mt-5 grid grid-cols-2 gap-5 max-lg:grid-cols-1">
            <div className="card p-6">
              <h2 className="mb-3 flex items-center gap-2 text-[16px] font-semibold">
                <Lightbulb size={18} className="text-amber-300" /> Key Insights
              </h2>
              <ul className="flex flex-col gap-2.5 text-[14px] text-slate-300">
                {(analysis.risks || []).map((r, i) => (
                  <li key={i} className="fade-in"><span className={`mr-2 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusStyle(r.sev).badge}`}>{t(statusStyle(r.sev).label)}</span>{tb(r.name)} — {tb(r.why)} · from {r.from} to {r.to}</li>
                ))}
                {!(analysis.risks || []).length && <li>{t('No risks reported by the analysis.')}</li>}
              </ul>
            </div>
            <div className="card p-6">
              <h2 className="mb-3 flex items-center gap-2 text-[16px] font-semibold">
                <Wrench size={18} className="text-sky-400" /> Recommendations
              </h2>
              <ul className="flex flex-col gap-2.5 text-[14px] text-slate-300">
                {(analysis.actions || []).map((a) => (
                  <li key={a.id}><b className="text-slate-100">{tb(a.title)}</b> — {tb(a.detail)}</li>
                ))}
                {!(analysis.actions || []).length && <li>{t('No recommendations from the analysis.')}</li>}
              </ul>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
