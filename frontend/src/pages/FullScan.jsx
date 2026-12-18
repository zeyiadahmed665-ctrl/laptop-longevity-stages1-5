import { useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Cpu, MemoryStick, HardDrive, BatteryCharging, ShieldCheck, Zap, Download, Link2, CheckCircle2, Loader2, Circle, CircleSlash, XCircle } from 'lucide-react'
import { runHardwareScan, startSecurityScan, securityStatus, connectFullScanner, uploadFullScanReport } from '../api.js'
import { statusStyle } from '../status.js'

// Full Scan page.
// Hardware stages come from the real /api/scan response (no invented progress).
// Security uses the backend job: start, then poll /api/security/status.
const STAGES = [
  { id: 'cpu', label: 'CPU & Performance', Icon: Cpu },
  { id: 'ram', label: 'RAM Analysis', Icon: MemoryStick },
  { id: 'storage', label: 'Storage Health', Icon: HardDrive },
  { id: 'battery', label: 'Battery Health', Icon: BatteryCharging },
  { id: 'security', label: 'Security Scan', Icon: ShieldCheck },
]

const statusIcon = {
  waiting: <Circle size={20} className="text-slate-500" />,
  running: <Loader2 size={20} className="animate-spin text-sky-400" />,
  completed: <CheckCircle2 size={20} className="text-emerald-400" />,
  unavailable: <CircleSlash size={20} className="text-amber-400" />,
  failed: <XCircle size={20} className="text-red-400" />,
  crit: <XCircle size={20} className="text-red-400" />,
  warn: <CheckCircle2 size={20} className="text-orange-400" />,
}

export default function FullScan() {
  const { t, tb } = useLang()
  const [stages, setStages] = useState(() =>
    Object.fromEntries(STAGES.map((s) => [s.id, { status: 'waiting', detail: t('Waiting to start') }])),
  )
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [token, setToken] = useState('')
  const [consent, setConsent] = useState(false)
  const [scannerState, setScannerState] = useState('idle') // idle|connecting|scanning|uploading|done|failed
  const [fullReport, setFullReport] = useState(null)
  const [scannerError, setScannerError] = useState(null)

  async function connectScanner() {
    setScannerError(null); setFullReport(null)
    if (!token.trim()) { setScannerError(t('Paste the pairing token printed by the scanner.')); return }
    if (!consent) { setScannerError(t('Please tick consent first: results are shown here and uploaded only with your approval.')); return }
    try {
      setScannerState('connecting')
      setScannerState('scanning')
      const report = await connectFullScanner(token.trim())
      setScannerState('uploading')
      const uploaded = await uploadFullScanReport(report)
      setFullReport({ raw: report, ...uploaded })
      setScannerState('done')
    } catch (e) {
      setScannerState('failed')
      setScannerError(e.message === 'Invalid pairing token'
        ? t('Invalid pairing token. Copy it exactly from the scanner window.')
        : t('Could not reach the scanner. Make sure you launched it manually and it is still running.'))
    }
  }

  function setStage(id, status, detail) {
    setStages((prev) => ({ ...prev, [id]: { status, detail } }))
  }

  async function run() {
    setRunning(true)
    setError(null)
    setResult(null)
    STAGES.forEach((s) => setStage(s.id, 'waiting', t('Waiting to start')))

    // 1) Hardware scan: one backend call, so hardware stages run together.
    ;['cpu', 'ram', 'storage', 'battery'].forEach((id) => setStage(id, 'running', t('Scanning…')))
    let scan
    try {
      scan = await runHardwareScan()
    } catch {
      ;['cpu', 'ram', 'storage', 'battery'].forEach((id) =>
        setStage(id, 'failed', t('Backend unreachable or scan failed')))
      setStage('security', 'failed', t('Not started'))
      setError(t('The scan could not run. Make sure the local backend is running, then try again.'))
      setRunning(false)
      return
    }

    const card = (key) => scan.cards?.find((c) => c.key === key)
    const finish = (id, c) =>
      c
        ? setStage(id, c.status === 'crit' ? 'crit' : c.status === 'warn' ? 'warn' : 'completed',
            `${c.value} · score ${Math.round(c.score)}/100${c.status === 'crit' ? ' · CRITICAL' : c.status === 'warn' ? ' · WARNING' : ''}`)
        : setStage(id, 'unavailable', t('Not detected on this machine'))
    finish('cpu', card('cpu'))
    finish('ram', card('ram'))
    finish('storage', card('ssd'))
    finish('battery', card('battery'))
    setResult(scan)

    // 2) Security scan: backend job with real polling.
    setStage('security', 'running', t('Starting security scan…'))
    try {
      await startSecurityScan()
      for (;;) {
        const st = await securityStatus()
        if (st.state === 'running') {
          setStage('security', 'running', `Scanning… ${st.elapsed ?? 0}s`)
          await new Promise((r) => setTimeout(r, 1200))
          continue
        }
        if (st.state === 'done' || st.state === 'completed' || st.state === 'finished') {
          setStage('security', 'completed', `${st.found ?? 0} finding(s) · ${st.elapsed ?? 0}s`)
        } else if (st.state === 'error' || st.error) {
          setStage('security', 'failed', st.error || t('Security scan failed'))
        } else {
          setStage('security', 'completed', `${st.found ?? 0} finding(s)`)
        }
        break
      }
    } catch {
      setStage('security', 'failed', t('Security scan could not start'))
    }
    setRunning(false)
  }

  return (
    <div>
      <h1 className="text-[26px] font-semibold tracking-tight">{t('Full Scan')}</h1>
      <p className="mt-1 text-[15px] text-slate-400">
        Real hardware and security scan of this machine. Works offline.
      </p>

      <div className="card mt-7 p-6">
        <div className="flex flex-col gap-1">
          {STAGES.map(({ id, label, Icon }) => (
            <div key={id} className={`fade-in flex items-center gap-4 rounded-lg px-3 py-3 hover:bg-white/[0.03] ${statusStyle(stages[id].status).glow}`}>
              {statusIcon[stages[id].status]}
              <Icon size={19} strokeWidth={1.9} className="text-sky-400" />
              <div className="flex-1">
                <div className="text-[15px] font-medium">{t(label)}</div>
                <div className="text-[13px] text-slate-400">{tb(stages[id].detail)}</div>
              </div>
              <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusStyle(stages[id].status).badge}`}>{t(statusStyle(stages[id].status).label)}</span>
            </div>
          ))}
        </div>
      </div>

      {error && <p className="mt-4 text-[14.5px] text-red-300">{error}</p>}

      {result?.mode === 'browser' && (
        <div className="card mt-5 p-5 text-[14px] text-amber-200">
          {t('Preliminary browser scan: RAM and storage are estimates; battery health, disk wear, and CPU temperature are unavailable in a browser. Download the Full Scanner below for the complete report.')}
        </div>
      )}

      {result && (
        <p className="mt-5 text-[15px] text-slate-300">
          {t('Overall Health')}: <b className="text-white">{Math.round(result.score)}%</b>
          {' '}· status: {result.status}
        </p>
      )}

      <button
        onClick={run}
        disabled={running}
        className="mt-7 flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white transition-colors hover:bg-blue-500 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-sky-400"
      >
        {running ? <Loader2 size={18} className="animate-spin" /> : <Zap size={18} />}
        {running ? t('Scanning…') : t('Run Full Scan')}
      </button>

      <div className="card mt-8 p-6">
        <h2 className="text-[18px] font-semibold">{t('Download Full Scanner')}</h2>
        <p className="mt-1 text-[14px] text-slate-400">
          {t('For the complete hardware report, download the scanner, launch it yourself, then paste the pairing token it prints. Nothing runs or uploads without your approval.')}
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <a href="/download/full_scanner.py" download className="flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-[14.5px] font-semibold text-white hover:bg-emerald-500">
            <Download size={17} /> {t('Scanner script (Python)')}
          </a>
          <a href="/download/full-scanner-linux.sh" download className="flex items-center gap-2 rounded-lg border border-slate-600 px-5 py-2.5 text-[14.5px] font-semibold text-slate-200 hover:bg-white/5">
            <Download size={17} /> Linux
          </a>
          <a href="/download/full-scanner-windows.bat" download className="flex items-center gap-2 rounded-lg border border-slate-600 px-5 py-2.5 text-[14.5px] font-semibold text-slate-200 hover:bg-white/5">
            <Download size={17} /> Windows
          </a>
        </div>
        <p className="mt-3 text-[13px] text-slate-500">
          {t('The Full Scanner measures OS, CPU cores, RAM, storage total/free, and battery charge/health on Linux. GPU, disk SMART/wear, CPU model and temperature are unavailable; battery health is unavailable on Windows. It needs Python 3 (python.org on Windows). The pairing token is single-use and expires in 10 minutes.')}
        </p>
        <ol className="mt-4 list-decimal space-y-1 ps-5 text-[13.5px] text-slate-400">
          <li>{t('Download the script plus your system launcher into the same folder.')}</li>
          <li>{t('Launch the launcher yourself (Linux: sh full-scanner-linux.sh · Windows: double-click the .bat).')}</li>
          <li>{t('Paste the pairing token it prints below, tick consent, and connect.')}</li>
        </ol>
        <input value={token} onChange={(e) => setToken(e.target.value)} placeholder={t('Pairing token')}
          className="mt-4 w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-2.5 text-[14px] text-white" />
        <label className="mt-3 flex items-start gap-2 text-[13.5px] text-slate-300">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-0.5" />
          {t('I approve connecting to the scanner on my computer and uploading its hardware summary (no files, no secrets, no identifiers) to show my full report.')}
        </label>
        <button onClick={connectScanner} disabled={['connecting','scanning','uploading'].includes(scannerState)}
          className="mt-4 flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
          {['connecting','scanning','uploading'].includes(scannerState) ? <Loader2 size={18} className="animate-spin" /> : <Link2 size={18} />}
          {scannerState === 'scanning' ? t('Scanning your device…') : scannerState === 'uploading' ? t('Preparing your report…') : t('Connect & Run Full Scan')}
        </button>
        {scannerError && <p className="mt-3 text-[14px] text-red-300">{scannerError}</p>}
        {fullReport && (
          <div className="mt-5 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-5 text-[14.5px] text-slate-200">
            <div className="font-semibold text-emerald-300">{t('Full report received')}</div>
            <ul className="mt-2 space-y-1">
              <li>OS: {fullReport.report.os} ({fullReport.report.arch})</li>
              <li>CPU cores: {fullReport.report.cpu_cores_logical ?? t('Unavailable')}</li>
              <li>RAM: {fullReport.report.ram_gb ?? t('Unavailable')} GB</li>
              <li>Storage: {fullReport.report.storage_free_gb ?? '—'} / {fullReport.report.storage_total_gb ?? '—'} GB free</li>
              <li>{t('Battery')}: {fullReport.report.battery_charge_percent != null ? `${fullReport.report.battery_charge_percent}% charge` : t('Unavailable')}
                {fullReport.report.battery_health_percent != null ? ` · Health ${fullReport.report.battery_health_percent}%` : ` · ${t('Health unavailable')}`}</li>
            </ul>
            {(fullReport.insights || []).map((i) => <p key={i} className="mt-2 text-amber-200">{i}</p>)}
            {(fullReport.unavailable || []).length > 0 && (
              <p className="mt-2 text-[13px] text-slate-400">{t('Unavailable in this scan')}: {fullReport.unavailable.join(' · ')}</p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
