// Byte privacy regression tests (node --test).
// The latest local scan must stay local unless the user explicitly opts in.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { askByte, sanitizeByteScanContext } from '../frontend/src/api.js'
import { createReportStore, createMemoryBackend } from '../frontend/src/reportsDb.js'

const latestReport = {
  id: 'report-secret-id',
  deviceProfileId: 'profile-secret-id',
  createdAt: 123456789,
  kind: 'full-scanner',
  payload: {
    scanner: 'laptop-longevity-full-scanner',
    scanned_at: 123456789,
    hostname: 'ziad-laptop',
    username: 'ziad',
    serial: 'SECRET-SERIAL',
    path: '/home/ziad/private',
    os: 'Linux',
    arch: 'x86_64',
    model: 'Dell Vostro 15-3510',
    cpu_model: 'Intel i5-1135G7',
    cpu_cores_logical: 8,
    ram_gb: 7.5,
    storage_total_gb: 512,
    storage_free_gb: 120,
    gpus: [{ name: 'NVIDIA MX350', vram_gb: 2, serial: 'GPU-SECRET' }],
    disk: { name: 'SSD', type: 'ssd', wear_percent: 20, serial: 'DISK-SECRET' },
    battery: { charge_percent: 100, health_percent: 24.2, serial: 'BAT-SECRET' },
    unavailable: ['CPU temperature'],
    future_personal_field: 'must stay local',
  },
}

function makeHarness({ fail = false } = {}) {
  const calls = []
  let latestReads = 0
  const reportStoreFactory = () => ({
    async latest() {
      latestReads += 1
      return structuredClone(latestReport)
    },
  })
  const fetchImpl = async (url, options) => {
    calls.push({ url, options, body: JSON.parse(options.body) })
    return {
      ok: !fail,
      status: fail ? 502 : 200,
      async json() {
        return fail
          ? { detail: 'Byte could not reach the AI service.' }
          : { reply: 'ok' }
      },
    }
  }
  return {
    calls,
    fetchImpl,
    reportStoreFactory,
    get latestReads() { return latestReads },
  }
}

test('Byte sends no report by default and does not read IndexedDB', async () => {
  const h = makeHarness()
  const reply = await askByte('hello', [], {
    fetchImpl: h.fetchImpl,
    reportStoreFactory: h.reportStoreFactory,
  })
  assert.equal(reply, 'ok')
  assert.equal(h.latestReads, 0)
  assert.equal(h.calls.length, 1)
  assert.equal(h.calls[0].url, '/api/byte/chat')
  assert.equal(h.calls[0].body.include_scan_consent, false)
  assert.equal(h.calls[0].body.context, null)
  assert.doesNotMatch(JSON.stringify(h.calls[0].body), /SECRET|ziad-laptop|profile-secret/)
})

test('message without consent has no device report even if one exists', async () => {
  const h = makeHarness()
  await askByte('explain my battery', [{ from: 'user', text: 'hi' }], {
    includeLatestScan: false,
    fetchImpl: h.fetchImpl,
    reportStoreFactory: h.reportStoreFactory,
  })
  assert.equal(h.latestReads, 0)
  assert.equal(h.calls[0].body.context, null)
})

test('with consent only required technical context is attached', async () => {
  const h = makeHarness()
  await askByte('explain my scan', [], {
    includeLatestScan: true,
    fetchImpl: h.fetchImpl,
    reportStoreFactory: h.reportStoreFactory,
  })
  assert.equal(h.latestReads, 1)
  const body = h.calls[0].body
  assert.equal(body.include_scan_consent, true)
  assert.equal(body.context.kind, 'full-scanner')
  assert.equal(body.context.report.cpu_model, 'Intel i5-1135G7')
  assert.equal(body.context.report.battery.health_percent, 24.2)
  assert.equal(body.context.report.disk.wear_percent, 20)
  const serialized = JSON.stringify(body)
  assert.doesNotMatch(serialized, /SECRET|ziad-laptop|profile-secret|report-secret|future_personal_field|scanned_at|hostname|username|serial|private/)
})

test('turning consent off restores local-only Byte messages', async () => {
  const h = makeHarness()
  const base = { fetchImpl: h.fetchImpl, reportStoreFactory: h.reportStoreFactory }
  await askByte('with scan', [], { ...base, includeLatestScan: true })
  await askByte('without scan', [], { ...base, includeLatestScan: false })
  assert.equal(h.latestReads, 1, 'second message must not read the report again')
  assert.ok(h.calls[0].body.context)
  assert.equal(h.calls[1].body.include_scan_consent, false)
  assert.equal(h.calls[1].body.context, null)
})

test('Gemini failure performs no undisclosed fallback upload', async () => {
  const h = makeHarness({ fail: true })
  await assert.rejects(
    askByte('explain my scan', [], {
      includeLatestScan: true,
      fetchImpl: h.fetchImpl,
      reportStoreFactory: h.reportStoreFactory,
    }),
    /could not reach the AI service/,
  )
  assert.equal(h.calls.length, 1, 'exactly one Byte request, no fallback upload')
  assert.equal(h.calls[0].url, '/api/byte/chat')
})

test('sanitizer is an allowlist for unknown and nested fields', () => {
  const clean = sanitizeByteScanContext(latestReport.payload)
  assert.deepEqual(Object.keys(clean).sort(), [
    'arch', 'battery', 'cpu_cores_logical', 'cpu_model', 'disk', 'gpus',
    'model', 'os', 'ram_gb', 'storage_free_gb', 'storage_total_gb',
    'unavailable',
  ])
  assert.deepEqual(clean.gpus, [{ name: 'NVIDIA MX350', vram_gb: 2 }])
})

test('save and restore local report makes no network call', async () => {
  const originalFetch = globalThis.fetch
  let calls = 0
  globalThis.fetch = async () => { calls += 1; throw new Error('network forbidden') }
  try {
    const backend = createMemoryBackend()
    const first = createReportStore({ backend, deviceProfileId: 'device-a' })
    await first.save('full-scanner', latestReport.payload)
    const reopened = createReportStore({ backend, deviceProfileId: 'device-a' })
    assert.equal((await reopened.latest()).payload.cpu_model, 'Intel i5-1135G7')
    assert.equal(calls, 0)
  } finally {
    globalThis.fetch = originalFetch
  }
})
