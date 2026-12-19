// All backend calls live here, so components stay simple.
// In development Vite proxies /api to FastAPI on port 8000.
// Public-website rule: the visitor's device is scanned, never the
// server's. Browser values are labelled measured / estimated /
// unavailable; reports are kept locally (reportsDb.js) and uploaded
// only with explicit consent.
import { reportStore } from './reportsDb.js'
import { normalizeScan } from './scanReport.js'

const LOCAL_AGENT = 'http://127.0.0.1:8000'
// The old local agent (port 8000) is only probed when this page itself was
// served locally. On the public HTTPS site, probing http://127.0.0.1:8000
// is blocked by the browser (CORS/private-network) and spams the console;
// public visitors use Browser Scan or the explicit Full Scanner (8765,
// pairing token) instead. Never substitute the server's localhost.
export function isLocalPage() {
  return ['127.0.0.1', 'localhost', '::1'].includes(window.location.hostname)
}
export class LocalAgentDisconnected extends Error {
  constructor() { super('Local agent disconnected'); this.code = 'local-agent-disconnected' }
}
async function agentFetch(path, opts) {
  const r = await fetch(path, opts).catch(() => null)
  if (r?.ok) return r
  if (!isLocalPage()) throw new LocalAgentDisconnected()
  return fetch(LOCAL_AGENT + path, opts)
}
export async function localAgentStatus() {
  if (!isLocalPage()) return 'disconnected'
  try { const r = await fetch(LOCAL_AGENT + '/api/health'); return r.ok ? 'connected' : 'disconnected' }
  catch { return 'disconnected' }
}

export async function fetchLocal() {
  const res = await agentFetch('/api/local')
  if (!res.ok) throw new Error('Local readings unavailable')
  return res.json()
}

export async function fetchAnalysis() {
  const form = new FormData()
  form.append('use_local', '1')
  const res = await agentFetch('/api/analyze', { method: 'POST', body: form })
  if (!res.ok) throw new Error('Analysis unavailable')
  return res.json()
}

// Detect the VISITOR's device from browser-supported APIs only.
export async function detectVisitor() {
  const ua = navigator.userAgent || ''
  let os = null
  try {
    const hints = await navigator.userAgentData?.getHighEntropyValues?.(['platform'])
    if (hints?.platform) os = hints.platform
  } catch { /* UA-CH unavailable */ }
  if (!os) {
    os = /Windows/i.test(ua) ? 'Windows'
      : /Macintosh|Mac OS X/i.test(ua) ? 'macOS'
      : /Android/i.test(ua) ? 'Android'
      : /iPhone|iPad/i.test(ua) ? 'iOS'
      : /Linux/i.test(ua) ? 'Linux'
      : navigator.platform || 'Unknown'
  }
  let battery = {}
  try {
    const b = await navigator.getBattery?.()
    if (b) battery = { battery_percent: Math.round(b.level * 100), plugged: b.charging }
  } catch { /* battery API unavailable */ }
  let gpu = ''
  try {
    const adapter = await navigator.gpu?.requestAdapter()
    const info = adapter?.info || {}
    gpu = [info.vendor, info.architecture, info.device].filter(Boolean).join(' ')
    if (!gpu) {
      const gl = document.createElement('canvas').getContext('webgl')
      gpu = gl ? String(gl.getParameter(gl.RENDERER) || '') : ''
    }
  } catch { /* GPU info unavailable */ }
  let storage = {}
  try {
    const est = await navigator.storage?.estimate()
    if (est?.quota) storage = { storage_quota_gb: Math.round(est.quota / 1e9), storage_used_gb: Math.round((est.usage || 0) / 1e9) }
  } catch { /* storage estimate unavailable */ }
  return {
    visitor_os: os,
    cores: navigator.hardwareConcurrency || null,
    memory_gb: navigator.deviceMemory || null, // estimated, browser-capped at 8
    platform: navigator.platform || '', gpu, ...storage, ...battery,
  }
}

// Preliminary browser scan. Online: backend analysis of browser values.
// Offline (after the page loaded): same labelled values computed locally;
// Byte and uploads need internet, scanning/saving do not.
export async function runBrowserScan() {
  const visitor = await detectVisitor()
  try {
    const res = await fetch('/api/browser-scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(visitor),
    })
    if (!res.ok) throw new Error('browser scan failed')
    return { ...(await res.json()), visitor }
  } catch {
    return {
      mode: 'browser', offline: true, visitor, visitor_os: visitor.visitor_os,
      score: null, status: 'unavailable', cards: [],
      unavailable: ['battery health', 'disk SMART/wear', 'CPU model',
        'CPU temperature', 'real disk capacity', 'server analysis (offline)'],
      fields: [
        { key: 'visitor_os', value: visitor.visitor_os, kind: 'measured' },
        { key: 'cores', value: visitor.cores, kind: visitor.cores ? 'measured' : 'unavailable' },
        { key: 'ram_gb', value: visitor.memory_gb, kind: visitor.memory_gb ? 'estimated' : 'unavailable', note: 'browser caps reported RAM at 8 GB' },
        { key: 'gpu', value: visitor.gpu || null, kind: visitor.gpu ? 'measured' : 'unavailable' },
        { key: 'battery_charge_percent', value: visitor.battery_percent ?? null, kind: visitor.battery_percent != null ? 'measured' : 'unavailable' },
        { key: 'battery_health_percent', value: null, kind: 'unavailable', note: 'browsers cannot read battery health' },
        { key: 'storage_quota_gb', value: visitor.storage_quota_gb ?? null, kind: 'estimated', note: 'browser storage quota, not real disk size' },
        { key: 'cpu_temperature', value: null, kind: 'unavailable', note: 'browsers cannot read CPU temperature' },
        { key: 'disk_smart_wear', value: null, kind: 'unavailable', note: 'browsers cannot read SMART/disk wear' },
      ],
    }
  }
}

// Real one-click hardware scan: local agent when present on this device,
// otherwise the preliminary browser scan of the visitor's device.
export async function runHardwareScan() {
  if (!isLocalPage()) return runBrowserScan() // public site: no 8000 probe
  try {
    const res = await agentFetch('/api/scan', { method: 'POST' })
    if (res.ok) return res.json()
    throw new Error('agent unavailable')
  } catch {
    return runBrowserScan()
  }
}

// Security scan runs as a backend job; we poll its real status.
export async function startSecurityScan() {
  const res = await agentFetch('/api/security/start', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: 'quick' }),
  })
  if (!res.ok) throw new Error('Security scan could not start')
  return res.json()
}

export async function securityStatus() {
  const res = await agentFetch('/api/security/status')
  if (!res.ok) throw new Error('Security status unavailable')
  return res.json()
}

// Export: sends the analysis result to /api/report, which returns
// pandas tables + matplotlib charts generated offline by the backend.
export async function exportReport(analysis, lang = 'en') {
  const res = await fetch('/api/report', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ lang, analysis }),
  })
  if (!res.ok) throw new Error('Report export failed')
  return res.json()
}

// Byte chat: the backend holds the AI key; the browser never sees it.
// Privacy contract: the latest local scan is NOT read or sent unless the
// user explicitly opts in for this message. Even then, only an allowlist
// of technical scan fields is attached (no ids, profile ids, timestamps,
// hostnames, usernames, serials, paths, or other personal identifiers).
const BYTE_SCALAR_FIELDS = [
  'mode', 'visitor_os', 'os', 'os_release', 'arch', 'model', 'cpu_model',
  'cpu_cores_logical', 'cpu_cores_physical', 'cpu_temp_c', 'ram_gb',
  'ram_modules', 'ram_type', 'ram_speed_mhz', 'storage_total_gb',
  'storage_free_gb', 'score', 'status', 'measured_pct',
]
const BYTE_NESTED_FIELDS = {
  visitor: ['visitor_os', 'cores', 'memory_gb', 'gpu', 'storage_quota_gb',
    'storage_used_gb', 'battery_percent', 'plugged'],
  disk: ['name', 'type', 'size_gb', 'wear_percent', 'power_on_hours',
    'temp_c', 'written_tb', 'errors', 'smart_ok', 'health_status'],
  battery: ['charge_percent', 'health_percent', 'cycles', 'status', 'plugged'],
}
const BYTE_LIST_FIELDS = {
  fields: ['key', 'value', 'kind', 'note'],
  cards: ['key', 'value', 'score', 'status', 'health_percent'],
  gpus: ['name', 'vram_gb', 'temp_c'],
}

function bytePrimitive(value) {
  if (typeof value === 'string') return value.slice(0, 300)
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'boolean' || value === null) return value
  return undefined
}

function pickByteFields(source, fields) {
  const out = {}
  if (!source || typeof source !== 'object' || Array.isArray(source)) return out
  for (const field of fields) {
    const value = bytePrimitive(source[field])
    if (value !== undefined) out[field] = value
  }
  return out
}

// Exported for regression tests and reuse. This is deliberately an
// allowlist, not a denylist: unknown/future report fields stay local.
export function sanitizeByteScanContext(report) {
  const clean = pickByteFields(report, BYTE_SCALAR_FIELDS)
  if (!report || typeof report !== 'object' || Array.isArray(report)) return clean
  for (const [field, allowed] of Object.entries(BYTE_NESTED_FIELDS)) {
    const nested = pickByteFields(report[field], allowed)
    if (Object.keys(nested).length) clean[field] = nested
  }
  for (const [field, allowed] of Object.entries(BYTE_LIST_FIELDS)) {
    if (Array.isArray(report[field])) {
      clean[field] = report[field].slice(0, 24)
        .map((item) => pickByteFields(item, allowed))
        .filter((item) => Object.keys(item).length)
    }
  }
  if (Array.isArray(report.unavailable)) {
    clean.unavailable = report.unavailable
      .filter((item) => typeof item === 'string')
      .slice(0, 24)
      .map((item) => item.slice(0, 120))
  }
  if (report.source_labels && typeof report.source_labels === 'object'
      && !Array.isArray(report.source_labels)) {
    const labels = {}
    for (const key of ['cores', 'ram_gb', 'gpu', 'battery_charge_percent',
      'battery_health_percent', 'storage_quota_gb', 'cpu_temperature',
      'disk_smart_wear']) {
      const value = bytePrimitive(report.source_labels[key])
      if (value !== undefined) labels[key] = value
    }
    if (Object.keys(labels).length) clean.source_labels = labels
  }
  return clean
}

export async function askByte(message, history = [], options = {}) {
  const includeLatestScan = options?.includeLatestScan === true
  let context = null
  if (includeLatestScan) {
    try {
      const storeFactory = options.reportStoreFactory || reportStore
      const latest = await storeFactory().latest()
      if (latest?.payload) {
        // Normalize first so Byte explains the SAME canonical scan the
        // Dashboard/Full Scan/Health Report show, whatever its origin.
        const scan = normalizeScan(latest.payload, latest.kind, latest.createdAt)
        const report = sanitizeByteScanContext(scan?.raw || latest.payload)
        if (scan) {
          report.health = {
            score: scan.health.score, status: scan.health.status,
            insufficient: scan.health.insufficient,
            measured_components: scan.health.measuredComponents,
            explanation: scan.health.explanation.en,
          }
          report.components = Object.fromEntries(Object.entries(scan.components).map(([k, c]) => [k, {
            value: c.value, score: c.score, kind: c.kind, category: c.category, basis: c.basis.en,
            health_percent: c.healthPercent ?? null, wear_percent: c.wearPercent ?? null,
            temp_c: c.tempC ?? null,
          }]))
          report.insights = scan.insights.map((i) => i.en)
          report.recommendations = scan.recommendations.map((i) => i.en)
          report.unavailable = scan.unavailable
        }
        context = {
          source: 'latest local scan explicitly attached by the user',
          kind: ['browser', 'full-scanner', 'local-agent'].includes(latest.kind)
            ? latest.kind : 'local-scan',
          report,
        }
      }
    } catch { /* IndexedDB unavailable: send the message without a scan. */ }
  }

  const fetchImpl = options?.fetchImpl || globalThis.fetch
  const res = await fetchImpl('/api/byte/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      history,
      // The backend rejects scan context unless this explicit consent flag
      // is true. When the option is off, context is always null and the
      // local report store was not read at all.
      include_scan_consent: includeLatestScan,
      context,
    }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || 'Byte is unavailable right now.')
  return data.reply
}

// ── One-Click Local Agent ─────────────────────────────────────────────
// The agent is the same stdlib-only full_scanner.py, embedded in ONE
// installer file per OS. After that one-time install, this page
// launches it via the laptop-longevity:// protocol with a one-time
// nonce and auto-pairs -- no terminal, no token pasting. It listens
// only on 127.0.0.1:8765, auto-exits after 15 idle minutes, stops on
// /shutdown when permission is revoked. Detection is truthful: any
// failure (not installed, not running, browser blocking loopback)
// reports "disconnected", never a guessed "connected".
export const LOCAL_AGENT_BASE = 'http://127.0.0.1:8765'

async function fetchWithTimeout(fetchImpl, url, opts = {}, timeoutMs = 1500) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    return await fetchImpl(url, { ...opts, signal: opts.signal || controller.signal })
  } finally {
    clearTimeout(timer)
  }
}

// Probe the local agent's /health (no token, no hardware data returned).
export async function detectLocalAgent({ fetchImpl = globalThis.fetch, timeoutMs = 1500 } = {}) {
  try {
    const res = await fetchWithTimeout(fetchImpl, `${LOCAL_AGENT_BASE}/health`, {}, timeoutMs)
    if (!res.ok) return { status: 'disconnected', reason: `agent health returned ${res.status}` }
    const data = await res.json().catch(() => null)
    if (!data?.ok || data.scanner !== 'laptop-longevity-full-scanner') {
      return { status: 'disconnected', reason: 'unexpected response on port 8765' }
    }
    return {
      status: 'connected',
      version: data.version || null,
      capabilities: Array.isArray(data.capabilities) ? data.capabilities : [],
      diagnosticCategories: Array.isArray(data.diagnostic_categories)
        ? data.diagnostic_categories : [],
      // Diagnostics/scan/shutdown always need the token the agent
      // printed in its window; health itself needs none.
      pairingRequired: data.pairing_required !== false,
      autoPairPending: data.auto_pair_pending === true,
      protocolScheme: data.protocol_scheme || null,
    }
  } catch {
    return { status: 'disconnected', reason: 'agent not reachable on 127.0.0.1:8765' }
  }
}

// Cloud = this website's backend health. Offline still allows the
// local agent + saved reports; only uploads/Byte/server insights fail.
export async function detectCloudStatus({ fetchImpl = globalThis.fetch, timeoutMs = 4000 } = {}) {
  try {
    const res = await fetchWithTimeout(fetchImpl, '/api/health', {}, timeoutMs)
    return { status: res.ok ? 'online' : 'offline' }
  } catch {
    return { status: 'offline' }
  }
}

// Pure UI state machine (unit-tested): cloud / agent / permission /
// scanner. Invalid transitions are ignored, so the UI can never claim
// e.g. "scanner completed" without a run, or "approved" after a revoke
// without a fresh request.
export const initialAgentState = {
  cloud: 'unknown', // unknown | online | offline
  agent: 'unknown', // unknown | connected | disconnected
  permission: 'pending', // pending | approved | denied
  scanner: 'idle', // idle | running | completed | failed
}
export function nextAgentState(state, event) {
  const s = { ...initialAgentState, ...state }
  switch (event?.type) {
    case 'CLOUD_ONLINE': return { ...s, cloud: 'online' }
    case 'CLOUD_OFFLINE': return { ...s, cloud: 'offline' }
    case 'AGENT_CONNECTED': return { ...s, agent: 'connected' }
    case 'AGENT_DISCONNECTED':
      return { ...s, agent: 'disconnected',
        scanner: s.scanner === 'running' ? 'failed' : s.scanner }
    case 'PERMISSION_REQUESTED':
      return s.permission === 'approved' ? s : { ...s, permission: 'pending' }
    case 'PERMISSION_APPROVED':
      return s.permission === 'pending' ? { ...s, permission: 'approved' } : s
    case 'PERMISSION_DENIED':
    case 'PERMISSION_REVOKED':
      return { ...s, permission: 'denied',
        scanner: s.scanner === 'running' ? 'failed' : s.scanner }
    case 'SCANNER_STARTED':
      return s.permission === 'approved' && s.agent === 'connected'
        ? { ...s, scanner: 'running' } : s
    case 'SCANNER_COMPLETED':
      return s.scanner === 'running' ? { ...s, scanner: 'completed' } : s
    case 'SCANNER_FAILED':
      return s.scanner === 'running' ? { ...s, scanner: 'failed' } : s
    case 'SCANNER_RESET':
      return s.scanner === 'running' ? s : { ...s, scanner: 'idle' }
    default: return s
  }
}

// Per-OS SINGLE installer downloads (agent embedded, served by the
// backend allowlist). Double-click once: per-user install (no admin),
// protocol handler + shortcut, agent starts and opens this site.
export const AGENT_INSTALLERS = {
  windows: { file: 'install-agent-windows.bat', label: 'Download App for Windows (.bat)',
    installDir: '%LOCALAPPDATA%\\LaptopLongevityAgent' },
  linux: { file: 'install-agent-linux.sh', label: 'Download App for Linux (.sh)',
    installDir: '~/.local/share/laptop-longevity-agent' },
  macos: { file: 'install-agent-macos.command', label: 'Download App for macOS (.command)',
    installDir: '~/Library/Application Support/LaptopLongevityAgent' },
}
export function installerForOs(osName) {
  const os = /windows/i.test(osName || '') ? 'windows'
    : /mac/i.test(osName || '') ? 'macos' : 'linux'
  return { os, ...AGENT_INSTALLERS[os] }
}

// Full Scanner scan: token is single-use for the scan (diagnostics run
// first with the same token, then this consumes it).
export async function connectFullScanner(token, { fetchImpl = globalThis.fetch, signal } = {}) {
  const res = await fetchImpl(`${LOCAL_AGENT_BASE}/scan`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Pairing-Token': token },
    body: '{}',
    signal,
  })
  if (res.status === 401) throw new Error('Invalid pairing token')
  if (!res.ok) throw new Error('Scanner connection failed')
  return res.json()
}

// Only called after the user explicitly consents in the UI.
export async function uploadFullScanReport(report) {
  const res = await fetch('/api/full-scan-report', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ consent: true, report }),
  })
  if (!res.ok) throw new Error('Upload failed')
  return res.json()
}

// Permission-based diagnostics: website sends only a category ID +
// approval; the local agent owns the fixed allowlist. These strings are
// the EXACT allowlisted commands shown in the permission panel (kept in
// sync with DIAGNOSTICS in scanner_downloads/full_scanner.py by tests).
export const DIAGNOSTIC_CATEGORIES = [
  { id: 'system', label: 'System (manufacturer, model, OS, uptime)' },
  { id: 'cpu', label: 'CPU (model, cores, threads, load)' },
  { id: 'ram', label: 'RAM' },
  { id: 'gpu', label: 'GPU' },
  { id: 'storage', label: 'Storage' },
  { id: 'smart', label: 'Disk SMART / wear' },
  { id: 'battery', label: 'Battery' },
  { id: 'temps', label: 'Temperatures' },
]
const PS = 'powershell -NoProfile -NonInteractive -Command '
export const DIAGNOSTIC_COMMANDS = {
  linux: {
    system: 'uname -srm\nuptime -p\ncat /sys/class/dmi/id/sys_vendor\ncat /sys/class/dmi/id/product_name',
    cpu: 'lscpu\ncat /proc/loadavg',
    ram: 'free -h',
    gpu: 'lspci',
    storage: 'df -h /\nlsblk -d -o NAME,SIZE,TYPE,ROTA,MODEL',
    smart: 'smartctl --scan',
    battery: 'upower -e',
    temps: 'sensors',
  },
  windows: {
    system: `${PS}Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model | Format-List\n${PS}Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,LastBootUpTime | Format-List`,
    cpu: `${PS}Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,LoadPercentage | Format-List`,
    ram: `${PS}Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,Manufacturer | Format-List`,
    gpu: `${PS}Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion | Format-List`,
    storage: `${PS}Get-PhysicalDisk | Select-Object FriendlyName,MediaType,Size,HealthStatus | Format-List`,
    smart: `${PS}Get-CimInstance -Namespace root/wmi -Class MSStorageDriver_FailurePredictStatus | Select-Object PredictFailure,Reason | Format-List\n${PS}Get-PhysicalDisk | Get-StorageReliabilityCounter | Select-Object Wear,PowerOnHours,Temperature | Format-List`,
    battery: `${PS}Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining,BatteryStatus | Format-List`,
    temps: `${PS}Get-CimInstance -Namespace root/wmi -Class MSAcpi_ThermalZoneTemperature | Select-Object CurrentTemperature | Format-List`,
  },
  macos: {
    system: 'sw_vers\nsysctl -n hw.model\nuptime',
    cpu: 'sysctl -n machdep.cpu.brand_string\nsysctl -n hw.physicalcpu\nsysctl -n hw.logicalcpu\nsysctl -n vm.loadavg',
    ram: 'vm_stat\nsysctl -n hw.memsize',
    gpu: 'system_profiler SPDisplaysDataType',
    storage: 'df -h /',
    smart: 'system_profiler SPStorageDataType',
    battery: 'system_profiler SPPowerDataType',
    temps: 'pmset -g therm',
  },
}

export async function runDiagnostic(token, id, approved,
  { fetchImpl = globalThis.fetch, signal } = {}) {
  if (approved !== true) return { status: 'permission-denied', id }
  const res = await fetchImpl(`${LOCAL_AGENT_BASE}/diagnostic`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Pairing-Token': token },
    body: JSON.stringify({ id, approved: true }),
    signal,
  })
  if (res.status === 401) {
    const err = new Error('Invalid pairing token')
    err.code = 'invalid-token'
    throw err
  }
  return res.json()
}

// One-click flow: run every category sequentially (visible progress via
// onProgress), continuing past unavailable/permission-denied categories
// so one missing tool never hides the rest. Throws only on a bad token
// or an unreachable agent. Raw outputs stay in the page: they are never
// saved into the report or uploaded.
export async function runAllDiagnostics(token,
  { onProgress, fetchImpl = globalThis.fetch, signal } = {}) {
  const results = []
  for (const { id } of DIAGNOSTIC_CATEGORIES) {
    onProgress?.(id, 'running', null)
    const result = await runDiagnostic(token, id, true, { fetchImpl, signal })
    results.push(result)
    onProgress?.(id, result.status, result)
  }
  return results
}


// ── One-click direct flow ─────────────────────────────────────────────
// Click -> protocol launch with one-time nonce -> poll health ->
// POST /pair with the same nonce (allowed origin only) -> token.
// The user never opens a terminal or pastes anything. First time
// only: browser security requires one installer download+double-click.
export function makePairNonce(randomImpl) {
  const bytes = new Uint8Array(24)
  ;(randomImpl || globalThis.crypto).getRandomValues(bytes)
  return [...bytes].map((b) => b.toString(36).padStart(2, '0')).join('').slice(0, 40)
}
export function agentProtocolUrl(nonce) {
  return `laptop-longevity://start?nonce=${encodeURIComponent(nonce)}`
}
export async function pairWithAgent(nonce, { fetchImpl = globalThis.fetch } = {}) {
  const res = await fetchImpl(`${LOCAL_AGENT_BASE}/pair`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ nonce }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok || !data.token) {
    const err = new Error(data.detail || 'auto-pairing failed')
    err.code = 'auto-pair-failed'
    throw err
  }
  return data.token
}
export async function oneClickConnect({
  fetchImpl = globalThis.fetch,
  openImpl = (url) => { globalThis.location.href = url },
  nonce = makePairNonce(),
  attempts = 20, intervalMs = 600,
  sleep = (ms) => new Promise((r) => setTimeout(r, ms)),
  onStage,
} = {}) {
  onStage?.('launching')
  openImpl(agentProtocolUrl(nonce))
  for (let i = 0; i < attempts; i++) {
    await sleep(intervalMs)
    const agent = await detectLocalAgent({ fetchImpl, timeoutMs: 1200 })
    if (agent.status !== 'connected') continue
    onStage?.('pairing')
    try {
      const token = await pairWithAgent(nonce, { fetchImpl })
      onStage?.('paired')
      return { token, agent }
    } catch { /* agent up but nonce not registered yet; keep polling */ }
  }
  const err = new Error('agent not installed or not reachable')
  err.code = 'agent-not-installed'
  throw err
}
// Shortcut launch: agent opens site with token in fragment (never sent
// to server). Page reads it once and clears the hash.
export function readTokenFromFragment(hash) {
  const m = /[#&]agent-token=([A-Za-z0-9_-]+)/.exec(hash || '')
  return m ? m[1] : ''
}

// Revoke: stop the agent itself (best effort). The owner's token may
// shut it down even after the scan consumed it for reading.
export async function shutdownAgent(token, { fetchImpl = globalThis.fetch } = {}) {
  try {
    const res = await fetchImpl(`${LOCAL_AGENT_BASE}/shutdown`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Pairing-Token': token },
      body: '{}',
    })
    return res.ok
  } catch {
    return false
  }
}
