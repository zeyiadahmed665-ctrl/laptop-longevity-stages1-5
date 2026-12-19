import { useEffect, useReducer, useRef, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Cpu, MemoryStick, HardDrive, BatteryCharging, ShieldCheck, Zap, Download, Link2, CheckCircle2, Loader2, Circle, CircleSlash, XCircle, History, Trash2, UploadCloud, X, PanelRightOpen } from 'lucide-react'
import { runHardwareScan, runBrowserScan, detectVisitor, startSecurityScan, securityStatus, connectFullScanner, uploadFullScanReport, runDiagnostic, DIAGNOSTIC_COMMANDS, DIAGNOSTIC_CATEGORIES, AGENT_INSTALLERS, detectLocalAgent, detectCloudStatus, installerForOs, initialAgentState, nextAgentState, runAllDiagnostics, shutdownAgent, oneClickConnect, readTokenFromFragment } from '../api.js'
import { reportStore } from '../reportsDb.js'
import { normalizeScan, saveScan, latestScan } from '../scanReport.js'
import { statusStyle } from '../status.js'
import HardwareRows from '../components/HardwareRows.jsx'

// Full Scan page (public platform).
// - The visitor's own device is scanned, never the server's hardware.
// - Browser scan is preliminary and labelled measured/estimated/unavailable.
// - Full Scanner results are saved LOCALLY (IndexedDB) by default and are
//   uploaded only if the user separately ticks consent and clicks upload.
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

const kindBadge = {
  measured: 'border-emerald-500/40 text-emerald-300',
  estimated: 'border-amber-500/40 text-amber-300',
  unavailable: 'border-slate-600 text-slate-400',
}

export default function FullScan() {
  const { t, lang } = useLang()
  const [stages, setStages] = useState(() =>
    Object.fromEntries(STAGES.map((s) => [s.id, { status: 'waiting', detail: t('Waiting to start') }])),
  )
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [visitor, setVisitor] = useState(null)
  const [saved, setSaved] = useState([])
  const [token, setToken] = useState('')
  const [uploadConsent, setUploadConsent] = useState(false)
  const [scannerState, setScannerState] = useState('idle') // idle|connecting|scanning|done|uploading|uploaded|failed
  const [fullReport, setFullReport] = useState(null) // raw scanner report (local)
  const [uploaded, setUploaded] = useState(null) // server insights, only after consent
  const [scannerError, setScannerError] = useState(null)
  const [diagId, setDiagId] = useState('cpu')
  const [diagApproved, setDiagApproved] = useState(false)
  const [diagResult, setDiagResult] = useState(null)
  const diagOs = /Windows/i.test(visitor?.visitor_os || '') ? 'windows' : /macOS/i.test(visitor?.visitor_os || '') ? 'macos' : 'linux'
  const installer = installerForOs(visitor?.visitor_os || '')
  // One-click local agent state machine: cloud/agent/permission/scanner.
  const [agentState, dispatchAgent] = useReducer(nextAgentState, initialAgentState)
  const [agentInfo, setAgentInfo] = useState(null)
  const [showPermission, setShowPermission] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)  // install/permission side drawer
  const [diagProgress, setDiagProgress] = useState({})
  const [agentError, setAgentError] = useState(null)
  const [agentNote, setAgentNote] = useState(null)
  const [connecting, setConnecting] = useState(false)
  const abortRef = useRef(null)

  async function refreshAgentStatus() {
    const [cloud, agent] = await Promise.all([detectCloudStatus(), detectLocalAgent()])
    dispatchAgent({ type: cloud.status === 'online' ? 'CLOUD_ONLINE' : 'CLOUD_OFFLINE' })
    setAgentInfo(agent.status === 'connected' ? agent : null)
    dispatchAgent({ type: agent.status === 'connected' ? 'AGENT_CONNECTED' : 'AGENT_DISCONNECTED' })
    return agent
  }

  // One click: protocol-launch agent + auto-pair (no terminal, no
  // token paste). If not installed yet, drawer shows ONE installer.
  async function scanMyDevice() {
    setDrawerOpen(true); setAgentError(null); setAgentNote(null)
    if (token.trim()) { setShowPermission(true); return }
    setConnecting(true)
    try {
      const { token: paired } = await oneClickConnect({
        onStage: (stage) => setAgentNote(t(stage === 'launching'
          ? 'Starting the agent on your device…'
          : 'Agent found. Pairing automatically…')),
      })
      setToken(paired)
      await refreshAgentStatus()
      setAgentNote(t('Connected automatically. Approve diagnostics to see your full report.'))
      dispatchAgent({ type: 'PERMISSION_REQUESTED' })
      setShowPermission(true)
    } catch {
      await refreshAgentStatus()
      setAgentNote(null)
      setAgentError(t('Agent not installed yet. Download the one installer below, double-click it once, then come back and click Scan my device now.'))
    } finally { setConnecting(false) }
  }

  // Approve: run every diagnostic category sequentially with visible
  // progress, then the full scan; the canonical saved scan is what
  // Dashboard / Health Report / Byte read. Diagnostic raw output is
  // shown here only -- never saved into the report or uploaded.
  async function approveDiagnostics() {
    setAgentError(null); setAgentNote(null)
    let activeToken = token.trim()
    if (!activeToken) {
      try {
        const { token: paired } = await oneClickConnect()
        activeToken = paired; setToken(paired)
      } catch {
        setAgentError(t('Agent not installed yet. Download the one installer below, double-click it once, then come back and click Scan my device now.'))
        return
      }
    }
    dispatchAgent({ type: 'PERMISSION_REQUESTED' })
    dispatchAgent({ type: 'PERMISSION_APPROVED' })
    dispatchAgent({ type: 'SCANNER_STARTED' })
    setDiagProgress({})
    const controller = new AbortController()
    abortRef.current = controller
    try {
      await runAllDiagnostics(activeToken, {
        signal: controller.signal,
        onProgress: (id, status, result) =>
          setDiagProgress((prev) => ({ ...prev, [id]: { status, result } })),
      })
      const report = await connectFullScanner(activeToken, { signal: controller.signal })
      setFullReport(report); setUploaded(null); setUploadConsent(false)
      setScannerState('done')
      setResult(await saveLocal('full-scanner', report))
      dispatchAgent({ type: 'SCANNER_COMPLETED' })
      setAgentNote(t('Diagnostics and scan completed. Your report is saved on this device and shown on Dashboard and Health Report.'))
    } catch (e) {
      dispatchAgent({ type: 'SCANNER_FAILED' })
      if (e.name === 'AbortError') {
        setAgentError(t('Stopped: permission was revoked.'))
      } else if (e.message === 'Invalid pairing token') {
        setAgentError(t('Pairing expired. Click Scan my device now to reconnect automatically.'))
      } else {
        dispatchAgent({ type: 'AGENT_DISCONNECTED' })
        setAgentError(t('Could not reach the agent. Make sure it is still running, then press Recheck.'))
      }
    } finally {
      abortRef.current = null
    }
  }

  // Revoke: cancel anything in flight and stop the agent itself.
  async function revokeDiagnostics() {
    abortRef.current?.abort()
    dispatchAgent({ type: 'PERMISSION_REVOKED' })
    setShowPermission(false)
    const stopped = token.trim() ? await shutdownAgent(token.trim()) : false
    setAgentNote(stopped
      ? t('Permission revoked and the agent was stopped.')
      : t('Permission revoked in this page. The agent also exits by itself after 15 idle minutes.'))
    if (stopped) { setAgentInfo(null); dispatchAgent({ type: 'AGENT_DISCONNECTED' }) }
  }

  async function refreshSaved() {
    try { setSaved(await reportStore().list()) } catch { setSaved([]) }
  }

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') setDrawerOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    const fragToken = readTokenFromFragment(window.location.hash)
    if (fragToken) {
      setToken(fragToken); setDrawerOpen(true); setShowPermission(true)
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    detectVisitor().then(setVisitor).catch(() => {})
    refreshAgentStatus().catch(() => {})
    refreshSaved() // restore previous local reports after reopening the site
    // Restore the SAME latest canonical scan Dashboard/Health Report show.
    latestScan().then((latest) => {
      if (!latest?.scan) return
      setResult(latest.scan)
      if (latest.scan.kind === 'full-scanner' && latest.scan.raw) {
        setFullReport(latest.scan.raw); setScannerState('done')
      }
    }).catch(() => {})
  }, [])

  async function saveLocal(kind, payload) {
    try {
      const { scan } = await saveScan(kind, payload)
      await refreshSaved()
      return scan
    } catch { return normalizeScan(payload, kind, Date.now()) }
  }

  function setStage(id, status, detail) {
    setStages((prev) => ({ ...prev, [id]: { status, detail } }))
  }

  async function run() {
    setRunning(true)
    setError(null)
    setResult(null)
    STAGES.forEach((s) => setStage(s.id, 'waiting', t('Waiting to start')))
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
    const canonical = await saveLocal(scan.mode === 'browser' ? 'browser' : 'local-agent', scan)
    const finish = (id, c) =>
      c?.value
        ? setStage(id, c.status === 'crit' ? 'crit' : c.status === 'warn' ? 'warn' : 'completed',
            `${c.value}${c.score != null ? ` · score ${c.score}/100` : ''} · ${t(c.kind)}`)
        : setStage(id, 'unavailable', t('Not detected on this machine'))
    finish('cpu', canonical.components.cpu)
    finish('ram', canonical.components.ram)
    finish('storage', canonical.components.storage)
    finish('battery', canonical.components.battery)
    setResult(canonical)

    if (scan.mode === 'browser') {
      setStage('security', 'unavailable', t('Security scan needs the local agent'))
      setRunning(false)
      return
    }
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

  async function browserOnly() {
    setError(null)
    const scan = await runBrowserScan()
    setResult(await saveLocal('browser', scan))
  }

  // Connect to the scanner on THIS computer. The report stays local:
  // shown here and saved in IndexedDB. Nothing is uploaded in this step.
  async function connectScanner() {
    setScannerError(null); setFullReport(null); setUploaded(null); setUploadConsent(false)
    if (!token.trim()) { setScannerError(t('Paste the pairing token printed by the scanner.')); return }
    try {
      setScannerState('connecting')
      setScannerState('scanning')
      const report = await connectFullScanner(token.trim())
      setFullReport(report)
      setScannerState('done')
      // Save the canonical scan: Dashboard/Health Report/Byte read this
      // exact report (score, insights, unavailable reasons included).
      setResult(await saveLocal('full-scanner', report))
    } catch (e) {
      setScannerState('failed')
      setScannerError(e.message === 'Invalid pairing token'
        ? t('Invalid pairing token. Copy it exactly from the scanner window.')
        : t('Could not reach the scanner. Make sure you launched it manually and it is still running.'))
    }
  }

  // Separate, explicit step: only now may the summary go to the server
  // (for insights; the server does not store it).
  async function uploadReport() {
    if (!fullReport || !uploadConsent) return
    try {
      setScannerState('uploading')
      setUploaded(await uploadFullScanReport(fullReport))
      setScannerState('uploaded')
    } catch {
      setScannerState('done')
      setScannerError(t('Upload failed. Your report is still saved locally on this device.'))
    }
  }

  async function reopen(record) {
    const scan = normalizeScan(record.payload, record.kind, record.createdAt)
    setResult(scan)
    if (scan.kind === 'full-scanner' && scan.raw) {
      setFullReport(scan.raw); setUploaded(null); setScannerState('done')
    }
  }

  async function removeSaved(id) {
    try { await reportStore().remove(id); await refreshSaved() } catch { /* ignore */ }
  }

  const report = uploaded?.report
  const insights = uploaded?.insights || []
  const recommendations = uploaded?.recommendations || []
  const unavailable = uploaded?.unavailable || fullReport?.unavailable || []
  const unavailableReasons = uploaded?.unavailable_reasons || fullReport?.unavailable_reasons || {}
  const pick = (item) => (typeof item === 'string' ? item : item[lang] || item.en)

  return (
    <div>
      <h1 className="text-[26px] font-semibold tracking-tight">{t('Full Scan')}</h1>
      <p className="mt-1 text-[15px] text-slate-400">
        {t('Scan your own laptop from this page. Your report stays on your device.')}
      </p>
      {visitor && (
        <p className="mt-2 text-[13.5px] text-slate-400">
          {t('Detected device')}: <b className="text-slate-200">{visitor.visitor_os}</b>
          {visitor.cores ? ` · ${visitor.cores} ${t('logical cores')}` : ''}
          {' · '}{t('we scan this device, never the server')}
        </p>
      )}

      <div className="card mt-7 p-6">
        <h2 className="flex items-center gap-2 text-[18px] font-semibold">
          <Zap size={19} className="text-sky-400" /> {t('One-Click Local Agent')}
        </h2>
        <p className="mt-1 text-[14px] text-slate-400">
          {t('Click Scan my device now: the agent starts on your device and pairs automatically — no terminal, no token to paste. First time only, download one installer and double-click it once (browser security). Nothing is uploaded.')}
        </p>
        <div className="mt-4 flex flex-wrap gap-2 text-[12.5px] font-semibold">
          <span className="rounded-full border border-slate-600 px-3 py-1">
            {t('Cloud')}: {t(agentState.cloud === 'online' ? 'Online' : agentState.cloud === 'offline' ? 'Offline' : 'Checking…')}
          </span>
          <span className="rounded-full border border-slate-600 px-3 py-1">
            {t('Agent')}: {t(agentState.agent === 'connected' ? 'Connected' : agentState.agent === 'disconnected' ? 'Disconnected' : 'Checking…')}
            {agentInfo?.version ? ` · v${agentInfo.version}` : ''}
          </span>
          <span className="rounded-full border border-slate-600 px-3 py-1">
            {t('Permission')}: {t(agentState.permission === 'approved' ? 'Approved' : agentState.permission === 'denied' ? 'Denied' : 'Pending')}
          </span>
          <span className="rounded-full border border-slate-600 px-3 py-1">
            {t('Scanner')}: {t(agentState.scanner === 'running' ? 'Running' : agentState.scanner === 'completed' ? 'Completed' : agentState.scanner === 'failed' ? 'Failed' : 'Idle')}
          </span>
          <button onClick={refreshAgentStatus} className="rounded-full border border-slate-600 px-3 py-1 text-sky-300 hover:bg-white/5">
            {t('Recheck')}
          </button>
        </div>

        <button onClick={scanMyDevice} disabled={connecting}
          className="mt-4 flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
          <Zap size={18} /> {connecting ? t('Connecting…') : t('Scan my device now')}
        </button>
        <a href={`/download/${installer.file}`} download
          className="mt-3 flex w-fit items-center gap-2 rounded-lg border border-emerald-500/50 px-5 py-2.5 text-[14.5px] font-semibold text-emerald-300 hover:bg-emerald-500/10">
          <Download size={17} /> {t(installer.label)}
        </a>
        <p className="mt-2 text-[13px] text-slate-400">
          {t('The app installs on your device like any program: double-click its icon to open Laptop Longevity locally and scan this device directly.')}
        </p>
        {agentError && <p className="mt-3 text-[14px] text-red-300">{agentError}</p>}
        {agentNote && <p className="mt-3 text-[14px] text-emerald-300">{agentNote}</p>}
      </div>

      {drawerOpen && (
        <div className="fixed inset-0 z-50" role="dialog" aria-modal="true"
          aria-label={t('Install / Allow diagnostics')}>
          <button aria-label={t('Close')} onClick={() => setDrawerOpen(false)}
            className="absolute inset-0 h-full w-full bg-black/60" />
          <aside data-testid="agent-drawer"
            style={{ insetInlineEnd: 0 }}
            className="absolute top-0 flex h-full w-[min(460px,94vw)] flex-col overflow-y-auto border-s border-slate-700 bg-[#0b1220] p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <h2 className="flex items-center gap-2 text-[18px] font-semibold">
                <Zap size={19} className="text-sky-400" /> {t('One-Click Local Agent')}
              </h2>
              <button aria-label={t('Close')} onClick={() => setDrawerOpen(false)}
                className="rounded-lg border border-slate-600 p-1.5 text-slate-300 hover:bg-white/5">
                <X size={17} />
              </button>
            </div>
            <p className="mt-1 text-[13.5px] text-slate-400">
              {t('Agent')}: {t(agentState.agent === 'connected' ? 'Connected' : agentState.agent === 'disconnected' ? 'Disconnected' : 'Checking…')}
              {' · '}{t('Permission')}: {t(agentState.permission === 'approved' ? 'Approved' : agentState.permission === 'denied' ? 'Denied' : 'Pending')}
              {' · '}{t('Scanner')}: {t(agentState.scanner === 'running' ? 'Running' : agentState.scanner === 'completed' ? 'Completed' : agentState.scanner === 'failed' ? 'Failed' : 'Idle')}
            </p>
            <div className="mt-3 flex gap-2">
              <button onClick={scanMyDevice} disabled={connecting}
                className="rounded-full bg-blue-600 px-4 py-1.5 text-[12.5px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
                {connecting ? t('Connecting…') : t('Scan my device now')}
              </button>
              <button onClick={refreshAgentStatus} className="rounded-full border border-slate-600 px-3 py-1 text-[12.5px] font-semibold text-sky-300 hover:bg-white/5">
                {t('Recheck')}
              </button>
            </div>
        {agentState.agent === 'disconnected' && (
          <div className="mt-4">
            <p className="text-[14px] text-amber-200">
              {t('First time only: download ONE installer for your system and double-click it. It installs everything itself — no terminal, no second file, no admin. Then come back here and click Scan my device now.')}
            </p>
            <div className="mt-3 flex flex-wrap gap-3">
              <a href={`/download/${installer.file}`} download
                className="flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-[14.5px] font-semibold text-white hover:bg-emerald-500">
                <Download size={17} /> {t(installer.label)}
              </a>
              {Object.values(AGENT_INSTALLERS).filter((i) => i.file !== installer.file).map((i) => (
                <a key={i.file} href={`/download/${i.file}`} download
                  className="flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2.5 text-[13.5px] font-semibold text-slate-400 hover:bg-white/5">
                  <Download size={15} /> {t(i.label)}
                </a>
              ))}
            </div>
            <ol className="mt-4 list-decimal space-y-1 ps-5 text-[13.5px] text-slate-400">
              <li>{t('Download the one installer above.')}</li>
              <li>{t('Double-click it once. It installs to')} <code dir="ltr">{installer.installDir}</code> {t('and registers the Scan button. No admin, no terminal.')}</li>
              <li>{t('Come back here and click Scan my device now — pairing and reports are automatic.')}</li>
            </ol>
          </div>
        )}

        {agentState.agent === 'connected' && (
          <div className="mt-4">
            {token.trim()
              ? <p className="text-[13.5px] text-emerald-300">{t('Paired automatically — no token to paste.')}</p>
              : <button onClick={scanMyDevice} disabled={connecting}
                  className="rounded-lg bg-blue-600 px-5 py-2.5 text-[14.5px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
                  {connecting ? t('Connecting…') : t('Connect automatically')}
                </button>}
            <details className="mt-3">
              <summary className="cursor-pointer text-[12.5px] text-slate-400">{t('Manual fallback token (only if auto-pairing fails)')}</summary>
              <input value={token} onChange={(e) => setToken(e.target.value)} placeholder={t('Pairing token')}
                className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-2.5 text-[14px] text-white" />
            </details>
            <div className="mt-3 flex flex-wrap gap-3">
              <button onClick={() => { dispatchAgent({ type: 'PERMISSION_REQUESTED' }); setShowPermission(true); setAgentError(null) }}
                disabled={agentState.scanner === 'running'}
                className="flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
                <ShieldCheck size={18} /> {t('Allow Device Diagnostics')}
              </button>
              {agentState.permission === 'approved' && (
                <button onClick={revokeDiagnostics}
                  className="rounded-lg border border-red-500/50 px-5 py-3 text-[14.5px] font-semibold text-red-300 hover:bg-red-500/10">
                  {t('Revoke permission & stop agent')}
                </button>
              )}
            </div>
          </div>
        )}

        {showPermission && agentState.agent === 'connected' && (
          <div className="mt-5 rounded-lg border border-amber-500/40 bg-amber-500/5 p-5">
            <h3 className="font-semibold">{t('Permission: read-only device diagnostics')}</h3>
            <p className="mt-1 text-[13.5px] text-slate-300">
              {t('Approving runs exactly these allowlisted read-only commands on your device, one category at a time, then the full hardware scan. No admin, no personal files, no serial numbers or hostnames. Diagnostic output stays in this page — it is not saved into your report and not uploaded. The scan report is saved locally and shown on Dashboard and Health Report.')}
            </p>
            <ul className="mt-3 space-y-3">
              {DIAGNOSTIC_CATEGORIES.map(({ id, label }) => (
                <li key={id}>
                  <div className="text-[13.5px] font-medium text-slate-200">{t(label)}</div>
                  <code className="mt-1 block whitespace-pre-wrap rounded bg-slate-900 px-3 py-2 text-[12.5px] text-amber-200" dir="ltr">
                    {DIAGNOSTIC_COMMANDS[diagOs][id]}
                  </code>
                </li>
              ))}
            </ul>
            <div className="mt-4 flex flex-wrap gap-3">
              <button onClick={approveDiagnostics} disabled={agentState.scanner === 'running'}
                className="rounded-lg bg-emerald-600 px-6 py-2.5 text-[14.5px] font-semibold text-white hover:bg-emerald-500 disabled:opacity-50">
                {agentState.scanner === 'running' ? t('Running…') : t('Approve & run all diagnostics + scan')}
              </button>
              <button onClick={() => { dispatchAgent({ type: 'PERMISSION_DENIED' }); setShowPermission(false) }}
                disabled={agentState.scanner === 'running'}
                className="rounded-lg border border-slate-600 px-5 py-2.5 text-[14.5px] font-semibold text-slate-200 hover:bg-white/5 disabled:opacity-50">
                {t('Reject')}
              </button>
            </div>
          </div>
        )}

        {Object.keys(diagProgress).length > 0 && (
          <ul className="mt-5 space-y-2">
            {DIAGNOSTIC_CATEGORIES.map(({ id, label }) => {
              const p = diagProgress[id]
              if (!p) return null
              return (
                <li key={id} className="rounded-lg border border-slate-700/60 px-4 py-2.5 text-[13.5px]">
                  <span className="font-medium text-slate-200">{t(label)}</span>
                  {' · '}<b>{t(p.status)}</b>
                  {p.result?.detail && <span className="text-slate-400"> — {p.result.detail}</span>}
                  {p.result?.output && (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-sky-400">{t('Output (stays on this device)')}</summary>
                      <pre className="mt-2 max-h-56 overflow-auto rounded bg-slate-900 p-3 text-[12px] text-slate-200" dir="ltr">{p.result.output}</pre>
                    </details>
                  )}
                </li>
              )
            })}
          </ul>
        )}
            {agentError && <p className="mt-3 text-[14px] text-red-300">{agentError}</p>}
            {agentNote && <p className="mt-3 text-[14px] text-emerald-300">{agentNote}</p>}
          </aside>
        </div>
      )}

      <div className="card mt-7 p-6">
        <div className="flex flex-col gap-1">
          {STAGES.map(({ id, label, Icon }) => (
            <div key={id} className={`fade-in flex items-center gap-4 rounded-lg px-3 py-3 hover:bg-white/[0.03] ${statusStyle(stages[id].status).glow}`}>
              {statusIcon[stages[id].status]}
              <Icon size={19} strokeWidth={1.9} className="text-sky-400" />
              <div className="flex-1">
                <div className="text-[15px] font-medium">{t(label)}</div>
                <div className="text-[13px] text-slate-400">{stages[id].detail}</div>
              </div>
              <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${statusStyle(stages[id].status).badge}`}>{t(statusStyle(stages[id].status).label)}</span>
            </div>
          ))}
        </div>
      </div>

      {error && <p className="mt-4 text-[14.5px] text-red-300">{error}</p>}

      {result?.kind === 'browser' && (
        <div className="card mt-5 p-5 text-[14px] text-amber-200">
          {t('Preliminary browser scan (not a full hardware scan): RAM and storage are estimates; battery health, disk wear, and CPU temperature are unavailable in a browser. Download the Full Scanner below for the complete report.')}
          {result.offline && <span> {t('You are offline: values were read locally; server analysis and Byte need internet.')}</span>}
          {(result.fields || []).length > 0 && (
            <ul className="mt-3 space-y-1.5 text-slate-200">
              {result.fields.map((f) => (
                <li key={f.key} className="flex flex-wrap items-center gap-2">
                  <span className="min-w-44 text-slate-400">{t(f.key)}</span>
                  <b>{f.value ?? t('Unavailable')}</b>
                  <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${kindBadge[f.kind]}`}>{t(f.kind)}</span>
                  {f.note && <span className="text-[12px] text-slate-500">{t(f.note)}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {result?.health && (
        <div className="mt-5 text-[15px] text-slate-300">
          {result.health.score != null ? (
            <p>{t('Overall Health')}: <b className="text-white">{result.health.score}%</b>
              {' '}· {t(statusStyle(result.health.status).label)}
              {' '}· {t('Measured data')}: {result.measuredPct ?? '—'}%</p>
          ) : (
            <p>{result.health.explanation[lang] || result.health.explanation.en}</p>
          )}
          {result.insights?.map((i, n) => (
            <p key={n} className="mt-1 text-amber-200">{i[lang] || i.en}</p>
          ))}
        </div>
      )}

      {result?.components && <HardwareRows scan={result} />}
      <p className="mt-7 max-w-3xl text-[13.5px] leading-relaxed text-slate-400">
        {t('Quick / Preliminary Device Check is the limited browser scan. For the complete report, click Scan my device now above — the agent starts and pairs automatically.')}
      </p>
      <div className="mt-3 flex flex-wrap gap-3">
        <button onClick={run} disabled={running}
          className="flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white transition-colors hover:bg-blue-500 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-sky-400">
          {running ? <Loader2 size={18} className="animate-spin" /> : <Zap size={18} />}
          {running ? t('Scanning…') : t('Quick / Preliminary Device Check')}
        </button>
        <button onClick={browserOnly} disabled={running}
          className="flex items-center gap-2 rounded-lg border border-slate-600 px-6 py-3 text-[15px] font-semibold text-slate-200 hover:bg-white/5 disabled:opacity-50">
          {t('Preliminary Browser Scan')}
        </button>
      </div>

      <div className="card mt-8 p-6">
        <h2 className="flex items-center gap-2 text-[18px] font-semibold"><History size={19} className="text-sky-400" /> {t('My saved reports (this device only)')}</h2>
        <p className="mt-1 text-[13.5px] text-slate-400">
          {t('Saved locally in your browser (IndexedDB). They are not uploaded to any server and stay here when you reopen the site.')}
        </p>
        {saved.length === 0
          ? <p className="mt-3 text-[14px] text-slate-500">{t('No saved reports yet. Run a scan and it will be kept here.')}</p>
          : (
            <ul className="mt-3 space-y-2">
              {saved.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-700/60 px-4 py-2.5 text-[14px]">
                  <span className="font-medium text-slate-200">{t(r.kind)}</span>
                  <span className="text-slate-400">{new Date(r.createdAt).toLocaleString(lang === 'ar' ? 'ar-EG' : 'en-GB')}</span>
                  <span className="flex-1" />
                  <button onClick={() => reopen(r)} className="font-semibold text-sky-400 underline">{t('Open')}</button>
                  <button onClick={() => removeSaved(r.id)} aria-label={t('Delete')} className="text-slate-400 hover:text-red-300"><Trash2 size={16} /></button>
                </li>
              ))}
            </ul>
          )}
      </div>

      <div className="card mt-8 p-6">
        <h2 className="text-[18px] font-semibold">{t('Full Scanner v2 — deep hardware scan')}</h2>
        <p className="mt-1 text-[14px] text-slate-400">
          {t('Deep scan, direct: click Scan my device now and approve once. First time only, download the one installer for your system and double-click it. No terminal, no files to move, no token to paste.')}
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <button onClick={scanMyDevice} disabled={connecting}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
            <Zap size={18} /> {connecting ? t('Connecting…') : t('Scan my device now')}
          </button>
          <a href={`/download/${installer.file}`} download className="flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-[14.5px] font-semibold text-white hover:bg-emerald-500">
            <Download size={17} /> {t(installer.label)}
          </a>
        </div>
        <p className="mt-3 text-[13px] text-slate-500">
          {t('The agent reads CPU model/cores, RAM, GPU, storage, battery charge/health, disk SMART/wear and temperatures when your system and tools allow it; anything it cannot read is shown as unavailable with the reason. It needs Python 3 (python.org on Windows/macOS).')}
        </p>
        <p className="mt-3 text-[13px] text-amber-200">
          {t('Honest limit: a browser cannot run Python or read deep hardware in RAM. The closest real version is this single self-contained file: standard library only, no libraries to install, runs temporarily on your device, listens only on 127.0.0.1, exits after the scan, and stores nothing except the report you save in this browser.')}
        </p>
        <ol className="mt-4 list-decimal space-y-1 ps-5 text-[13.5px] text-slate-400">
          <li>{t('First time only: download the one installer and double-click it.')}</li>
          <li>{t('Click Scan my device now and approve diagnostics once.')}</li>
          <li>{t('Your full report appears here and on Dashboard / Health Report, saved on this device only.')}</li>
        </ol>
        <details className="mt-4">
          <summary className="cursor-pointer text-[12.5px] text-slate-400">{t('Manual fallback token (only if auto-pairing fails)')}</summary>
          <input value={token} onChange={(e) => setToken(e.target.value)} placeholder={t('Pairing token')}
            className="mt-2 w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-2.5 text-[14px] text-white" />
        </details>
        <button onClick={connectScanner} disabled={['connecting', 'scanning', 'uploading'].includes(scannerState)}
          className="mt-4 flex items-center gap-2 rounded-lg bg-blue-600 px-6 py-3 text-[15px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
          {['connecting', 'scanning'].includes(scannerState) ? <Loader2 size={18} className="animate-spin" /> : <Link2 size={18} />}
          {scannerState === 'scanning' ? t('Scanning your device…') : t('Connect & Run Full Scanner v2')}
        </button>
        {scannerError && <p className="mt-3 text-[14px] text-red-300">{scannerError}</p>}
        <div className="mt-6 border-t border-slate-700/60 pt-4">
          <h3 className="font-semibold">{t('Permission-based diagnostics (read-only)')}</h3>
          <p className="mt-1 text-[13px] text-slate-400">{t('Only allowlisted read-only commands run on your device through the local scanner. The exact command is shown before execution. Nothing is uploaded or sent to Byte without your consent. Uncheck to revoke approval.')}</p>
          <select value={diagId} onChange={(e) => { setDiagId(e.target.value); setDiagApproved(false); setDiagResult(null) }}
            className="mt-3 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-[14px] text-white">
            {Object.keys(DIAGNOSTIC_COMMANDS[diagOs]).map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
          <code className="mt-2 block rounded bg-slate-900 px-3 py-2 text-[13px] text-amber-200" dir="ltr">{DIAGNOSTIC_COMMANDS[diagOs][diagId]}</code>
          <label className="mt-3 flex items-start gap-2 text-[13.5px] text-slate-300">
            <input type="checkbox" checked={diagApproved} onChange={(e) => setDiagApproved(e.target.checked)} className="mt-0.5" />
            {t('I approve running exactly this read-only command on my device')}
          </label>
          <button disabled={!diagApproved || !token}
            onClick={async () => setDiagResult(await runDiagnostic(token, diagId, diagApproved).catch(() => ({ status: 'unavailable', detail: 'scanner not reachable' })))}
            className="mt-3 rounded-lg border border-slate-600 px-5 py-2.5 text-[14.5px] font-semibold disabled:opacity-50">
            {t('Run diagnostic')}
          </button>
          {diagResult && <div className="mt-3 text-[13px]"><b>{t(diagResult.status)}</b>
            {diagResult.detail && <span className="text-slate-400"> — {diagResult.detail}</span>}
            {diagResult.output && <pre className="mt-2 max-h-64 overflow-auto rounded bg-slate-900 p-3 text-slate-200" dir="ltr">{diagResult.output}</pre>}</div>}
        </div>
        {fullReport && (
          <div className="mt-5 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-5 text-[14.5px] text-slate-200">
            <div className="font-semibold text-emerald-300">{t('Full report received and saved on this device')}</div>
            <ul className="mt-2 space-y-1">
              <li>OS: {fullReport.os} {fullReport.os_release} ({fullReport.arch}){fullReport.model ? ` · ${fullReport.model}` : ''}</li>
              <li>CPU: {fullReport.cpu_model || t('Unavailable')}
                {fullReport.cpu_cores_logical ? ` · ${fullReport.cpu_cores_logical} ${t('logical cores')}` : ''}
                {fullReport.cpu_cores_physical ? ` / ${fullReport.cpu_cores_physical} ${t('physical')}` : ''}
                {fullReport.cpu_temp_c != null ? ` · ${fullReport.cpu_temp_c}°C` : ''}</li>
              <li>RAM: {fullReport.ram_gb ?? t('Unavailable')} GB
                {fullReport.ram_type ? ` ${fullReport.ram_type}` : ''}
                {fullReport.ram_speed_mhz ? ` ${fullReport.ram_speed_mhz}MHz` : ''}
                {fullReport.ram_modules ? ` · ${fullReport.ram_modules} ${t('module(s)')}` : ''}</li>
              <li>GPU: {(fullReport.gpus || []).length
                ? fullReport.gpus.map((g) => `${g.name}${g.vram_gb ? ` (${g.vram_gb} GB)` : ''}${g.temp_c != null ? ` ${g.temp_c}°C` : ''}`).join(' · ')
                : t('Unavailable')}</li>
              <li>{t('Storage')}: {fullReport.storage_free_gb ?? '—'} / {fullReport.storage_total_gb ?? '—'} GB {t('free')}
                {fullReport.disk?.name ? ` · ${fullReport.disk.name}` : ''}
                {fullReport.disk?.type ? ` (${fullReport.disk.type})` : ''}
                {fullReport.disk?.wear_percent != null ? ` · ${t('wear')} ${fullReport.disk.wear_percent}%` : ''}
                {fullReport.disk?.smart_ok != null ? ` · SMART ${fullReport.disk.smart_ok ? 'OK' : t('problem')}` : ''}
                {fullReport.disk?.temp_c != null ? ` · ${fullReport.disk.temp_c}°C` : ''}</li>
              <li>{t('Battery')}: {fullReport.battery?.charge_percent != null ? `${fullReport.battery.charge_percent}% ${t('charge')}` : t('Unavailable')}
                {fullReport.battery?.health_percent != null ? ` · ${t('Health')} ${fullReport.battery.health_percent}%` : ` · ${t('Health unavailable')}`}
                {fullReport.battery?.cycles != null ? ` · ${fullReport.battery.cycles} ${t('cycles')}` : ''}</li>
            </ul>
            {insights.map((i, n) => <p key={n} className="mt-2 text-amber-200">{pick(i)}</p>)}
            {recommendations.map((i, n) => <p key={n} className="mt-1 text-slate-300">• {pick(i)}</p>)}
            {unavailable.length > 0 && (
              <p className="mt-2 text-[13px] text-slate-400">
                {t('Unavailable in this scan')}: {unavailable.map((u) =>
                  unavailableReasons[u] ? `${u} (${unavailableReasons[u]})` : u).join(' · ')}
              </p>
            )}
            {!uploaded && (
              <div className="mt-4 border-t border-slate-700/60 pt-4">
                <label className="flex items-start gap-2 text-[13.5px] text-slate-300">
                  <input type="checkbox" checked={uploadConsent} onChange={(e) => setUploadConsent(e.target.checked)} className="mt-0.5" />
                  {t('Optional: I approve uploading this hardware summary (no files, no secrets, no identifiers) to get server insights. It is not stored on the server. Without this, nothing leaves my device.')}
                </label>
                <button onClick={uploadReport} disabled={!uploadConsent || scannerState === 'uploading'}
                  className="mt-3 flex items-center gap-2 rounded-lg border border-slate-600 px-5 py-2.5 text-[14.5px] font-semibold text-slate-200 hover:bg-white/5 disabled:opacity-50">
                  {scannerState === 'uploading' ? <Loader2 size={16} className="animate-spin" /> : <UploadCloud size={16} />}
                  {t('Upload for insights')}
                </button>
              </div>
            )}
            {uploaded && <p className="mt-3 text-[13px] text-slate-400">{t('Insights received. The server did not store your report.')}</p>}
            {report && <span className="hidden">{report.os}</span>}
          </div>
        )}
      </div>
    </div>
  )
}
