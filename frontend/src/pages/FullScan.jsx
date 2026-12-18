import { useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Cpu, MemoryStick, HardDrive, BatteryCharging, ShieldCheck, Zap, CheckCircle2, Loader2, Circle, CircleSlash, XCircle } from 'lucide-react'
import { runHardwareScan, startSecurityScan, securityStatus } from '../api.js'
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
    </div>
  )
}
