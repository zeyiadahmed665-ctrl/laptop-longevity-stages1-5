// All backend calls live here, so components stay simple.
// In development Vite proxies /api to FastAPI on port 8000.
// Public-website rule: the visitor's device is scanned, never the
// server's. Browser values are labelled measured / estimated /
// unavailable; reports are kept locally (reportsDb.js) and uploaded
// only with explicit consent.
import { reportStore } from './reportsDb.js'

const LOCAL_AGENT = 'http://127.0.0.1:8000'
async function agentFetch(path, opts) {
  try {
    const r = await fetch(path, opts)
    if (r.ok) return r
    throw new Error('cloud')
  } catch {
    return fetch(LOCAL_AGENT + path, opts)
  }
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
      const ext = gl?.getExtension('WEBGL_debug_renderer_info')
      gpu = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : ''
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
// Real analysis context is attached so Byte explains actual results.
export async function askByte(message, history = []) {
  let context = null
  try {
    // The visitor's own latest locally-saved report is the source of truth.
    const latest = await reportStore().latest()
    if (latest) {
      context = { source: `local ${latest.kind} report saved on this device`,
        saved_at: new Date(latest.createdAt).toISOString(), report: latest.payload }
    }
  } catch { /* IndexedDB unavailable */ }
  if (!context) {
    try {
      const a = await fetchAnalysis()
      context = {
        score: a.score, status: a.status, measured_pct: a.measured_pct,
        cards: (a.cards || []).map((c) => ({ key: c.key, value: c.value, score: c.score, status: c.status })),
      }
    } catch { /* Byte still works without scan context */ }
  }

  const res = await fetch('/api/byte/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, context, history }),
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
