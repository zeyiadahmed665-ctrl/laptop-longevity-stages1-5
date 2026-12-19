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

// Full Scanner: user downloads + launches it manually; it prints a pairing
// token. The website talks to it on localhost only, with that token.
export async function connectFullScanner(token) {
  const res = await fetch('http://127.0.0.1:8765/scan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Pairing-Token': token },
    body: '{}',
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

// Permission-based diagnostics: website sends only an ID + approval; the
// local agent owns the fixed allowlist. Exact command shown in UI first.
export const DIAGNOSTIC_COMMANDS = {
  linux: { cpu: 'lscpu', memory: 'free -h', disk: 'df -h /', battery: 'upower -e', gpu: 'lspci', os: 'uname -a' },
  windows: { cpu: 'powershell Get-CimInstance Win32_Processor', memory: 'powershell Get-CimInstance Win32_PhysicalMemory', disk: 'powershell Get-PhysicalDisk', battery: 'powershell Get-CimInstance Win32_Battery', gpu: 'powershell Get-CimInstance Win32_VideoController', os: 'powershell Get-CimInstance Win32_OperatingSystem' },
  macos: { cpu: 'sysctl -n machdep.cpu.brand_string', memory: 'vm_stat', disk: 'df -h /', battery: 'system_profiler SPPowerDataType', gpu: 'system_profiler SPDisplaysDataType', os: 'sw_vers' },
}
export async function runDiagnostic(token, id, approved) {
  if (approved !== true) return { status: 'permission-denied', id }
  const res = await fetch('http://127.0.0.1:8765/diagnostic', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Pairing-Token': token },
    body: JSON.stringify({ id, approved: true }),
  })
  return res.json()
}
