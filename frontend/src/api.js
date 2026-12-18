// All backend calls live here, so components stay simple.
// In development Vite proxies /api to FastAPI on port 8000.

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

// Real one-click hardware scan of this machine.
export async function runHardwareScan() {
  try {
    const res = await agentFetch('/api/scan', { method: 'POST' })
    if (res.ok) return res.json()
    throw new Error('agent unavailable')
  } catch {
    // Web fallback: real values the browser itself can see.
    let battery = {}
    try {
      const b = await navigator.getBattery?.()
      if (b) battery = { battery_percent: Math.round(b.level * 100), plugged: b.charging }
    } catch { /* battery API unavailable */ }
    const res = await fetch('/api/browser-scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        cores: navigator.hardwareConcurrency || null,
        memory_gb: navigator.deviceMemory || null,
        platform: navigator.platform || '',
        ...battery,
      }),
    })
    if (!res.ok) throw new Error('Hardware scan failed')
    return res.json()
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
    const a = await fetchAnalysis()
    context = {
      score: a.score, status: a.status, measured_pct: a.measured_pct,
      cards: (a.cards || []).map((c) => ({ key: c.key, value: c.value, score: c.score, status: c.status })),
    }
  } catch { /* Byte still works without scan context */ }

  const res = await fetch('/api/byte/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, context, history }),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || 'Byte is unavailable right now.')
  return data.reply
}
