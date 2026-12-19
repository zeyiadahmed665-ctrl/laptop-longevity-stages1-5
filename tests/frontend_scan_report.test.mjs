// Canonical scan report: one source of truth across pages (node --test).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { normalizeScan, saveScan, latestScan } from '../frontend/src/scanReport.js'
import { createReportStore, createMemoryBackend } from '../frontend/src/reportsDb.js'

const fullRaw = {
  scanner: 'laptop-longevity-full-scanner', os: 'Linux', os_release: 'Mint',
  arch: 'x86_64', model: 'Dell Vostro 15-3510', cpu_model: 'Intel i5-1135G7',
  cpu_cores_logical: 8, cpu_cores_physical: 4, cpu_temp_c: null,
  ram_gb: 7.5, storage_total_gb: 512, storage_free_gb: 200,
  disk: { name: 'SSD', type: 'ssd', wear_percent: 7, smart_ok: true },
  battery: { charge_percent: 100, health_percent: 24.2, cycles: 500 },
  gpus: [{ name: 'NVIDIA MX350' }],
  unavailable: ['CPU temperature'],
  unavailable_reasons: { 'CPU temperature': 'no sensor' },
}

test('full scanner normalizes to one consistent scored report', () => {
  const scan = normalizeScan(fullRaw, 'full-scanner', 1000)
  assert.equal(scan.schema, 'll-scan-v1')
  assert.equal(scan.scannedAt, 1000)
  assert.equal(scan.components.battery.healthPercent, 24.2)
  assert.equal(scan.components.battery.kind, 'measured')
  assert.equal(scan.health.insufficient, false)
  assert.ok(scan.health.score > 0 && scan.health.score < 70)
  assert.deepEqual(scan.health.measuredComponents.sort(), ['battery', 'storage'])
  assert.equal(scan.components.ram.category, 'capacity')
  assert.equal(scan.components.ram.countsTowardHealth, false)
  assert.equal(scan.components.storage.category, 'health')
  assert.equal(scan.components.cpu.category, 'operating-condition')
  assert.ok(scan.insights.some((i) => /24\.2%/.test(i.en)))
  assert.equal(scan.unavailableReasons['CPU temperature'], 'no sensor')
  // No unsupported lifespan predictions anywhere.
  assert.doesNotMatch(JSON.stringify(scan.insights) + JSON.stringify(scan.recommendations),
    /thermal paste within|fan.*month|silicon|90% life/i)
})

test('browser scan is insufficient data, never a fake score', () => {
  const scan = normalizeScan({
    mode: 'browser', visitor_os: 'Windows',
    visitor: { visitor_os: 'Windows', cores: 8, memory_gb: 8, battery_percent: 80 },
    fields: [{ key: 'cores', value: 8, kind: 'measured' }],
  }, 'browser', 2000)
  assert.equal(scan.health.score, null)
  assert.equal(scan.health.insufficient, true)
  assert.equal(scan.components.ram.kind, 'estimated')
  assert.equal(scan.components.battery.score, null)
})

test('saved canonical scan is restored identically (reopen)', async () => {
  const backend = createMemoryBackend()
  const store1 = createReportStore({ backend, deviceProfileId: 'device-a' })
  const { scan } = await saveScan('full-scanner', fullRaw, store1)
  // Simulate closing/reopening: new store instance, same backend.
  const store2 = createReportStore({ backend, deviceProfileId: 'device-a' })
  const restored = await latestScan(store2)
  assert.equal(restored.scan.health.score, scan.health.score)
  assert.equal(restored.scan.components.battery.healthPercent, 24.2)
  assert.equal(restored.scan.scannedAt, scan.scannedAt)
  // Another device profile sees nothing.
  const other = createReportStore({ backend, deviceProfileId: 'device-b' })
  assert.equal(await latestScan(other), null)
})

test('legacy analysis with unsupported claims is filtered on read', () => {
  const scan = normalizeScan({
    score: 55, status: 'warn', measured_pct: 60,
    cards: [
      { key: 'cpu', value: 'Intel i5', score: 60, status: 'warn' },
      { key: 'ram', value: '8 GB', score: 60, status: 'warn' },
      { key: 'ssd', value: 'SSD', score: 90, status: 'ok', note: 'فاضي 40%' },
      { key: 'battery', value: '24.2% صحة', score: 0, status: 'crit', health_percent: 24.2 },
    ],
    evidence: [{ k: 'استهلاك التخزين (Wear)', v: '7%', real: true, src: 'smartctl' }],
    risks: [
      { name: 'المعجون الحراري (استبدال)', why: 'فئة U', sev: 'warn' },
      { name: 'المراوح (صيانة/استبدال)', why: '6 ساعة/يوم', sev: 'warn' },
      { name: 'السيليكون (CPU/GPU)', why: 'Stress 50/100', sev: 'ok' },
      { name: 'الـ SSD/HDD (استهلاك 90% عمر)', why: 'TBW مقدّر', sev: 'ok' },
      { name: 'البطارية أقل من حد الاستبدال (70%)', why: 'صحة حالية 24.2%', sev: 'crit' },
    ],
    actions: [
      { id: 'paste', title: 'غيّر المعجون الحراري خلال 1 شهر', detail: 'x' },
      { id: 'bkp', title: 'خد نسخة احتياطية', detail: 'y' },
    ],
  }, 'local-agent', 3000)
  assert.equal(scan.legacyRisks.length, 1)
  assert.match(scan.legacyRisks[0].name, /بطارية/)
  assert.deepEqual(scan.legacyActions.map((a) => a.id), ['bkp'])
  assert.equal(scan.health.insufficient, false)
})

test('RAM capacity + free disk alone cannot create a health score', () => {
  const scan = normalizeScan({ ...fullRaw, cpu_temp_c: 55,
    disk: { name: 'SSD', type: 'ssd', wear_percent: null, smart_ok: null },
    battery: { charge_percent: 100, health_percent: null } }, 'full-scanner', 4000)
  assert.equal(scan.health.score, null)
  assert.equal(scan.health.insufficient, true)
  assert.deepEqual(scan.health.healthIndicators, [])
  assert.equal(scan.components.ram.score > 0, true) // capacity indicator still shown
  assert.equal(scan.components.storage.score, null) // free space is not disk health
  assert.equal(scan.components.storage.capacityScore > 0, true)
  assert.match(scan.health.explanation.en, /do not count as health/)
})

test('one health indicator alone is insufficient; temperature never counts', () => {
  const scan = normalizeScan({ ...fullRaw, cpu_temp_c: 50,
    disk: { name: 'SSD', type: 'ssd', wear_percent: null, smart_ok: null } }, 'full-scanner', 5000)
  assert.equal(scan.health.score, null)
  assert.deepEqual(scan.health.healthIndicators, ['battery'])
})

test('SMART failure + battery health produce explained health score', () => {
  const scan = normalizeScan({ ...fullRaw,
    disk: { name: 'SSD', type: 'ssd', wear_percent: null, smart_ok: false } }, 'full-scanner', 6000)
  assert.equal(scan.health.insufficient, false)
  assert.deepEqual(scan.health.healthIndicators.sort(), ['battery', 'storage'])
  assert.match(scan.health.explanation.en, /storage, battery/)
})

test('stable readings: unknown CPU falls back to cores, never غير معروف', async () => {
  const { normalizeScan } = await import('../frontend/src/scanReport.js')
  const s = normalizeScan({ cards: [
    { key: 'cpu', value: 'غير معروف', note: '4 نواة / 8 Thread' },
    { key: 'gpu', value: 'غير معروف' }, { key: 'ram', value: '8 GB' }, { key: 'ssd', value: 'SSD', note: 'فاضي 50%' },
  ], evidence: [] }, 'local-agent', Date.now())
  assert.equal(s.components.cpu.value, '8 cores')
  assert.equal(s.components.gpu.value, null)
  assert.match(s.components.gpu.basis.ar, /غير متاح من المتصفح/)
  const b = normalizeScan({ mode: 'browser', visitor: { cores: 8 }, fields: [] }, 'browser', Date.now())
  assert.equal(b.components.cpu.value, '8 cores')
  assert.match(b.components.gpu.basis.ar, /غير متاح من المتصفح/)
})

test('hardwareRows shows every field or unavailable with reason', async () => {
  const { normalizeScan, hardwareRows } = await import('../frontend/src/scanReport.js')
  const s = normalizeScan({ mode: 'browser', visitor: { cores: 8, memory_gb: 8 }, fields: [] }, 'browser', Date.now())
  const rows = hardwareRows(s)
  assert.ok(rows.length >= 14)
  assert.equal(rows.find(r => r.label.en === 'CPU cores').value, '8 logical')
  const cpu = rows.find(r => r.label.en === 'CPU model')
  assert.equal(cpu.value, null); assert.match(cpu.reason.ar, /المتصفح/); assert.match(cpu.how.ar, /الفاحص الكامل/)
  assert.ok(rows.every(r => r.value != null || (r.reason && r.how)))
})

import { hardwareRows } from '../frontend/src/scanReport.js'
test('regression React #31: analysis model object never rendered', () => {
  const scan = normalizeScan({
    device: 'Dell Vostro 15-3510', cards: [], risks: [], actions: [],
    evidence: [{ k: 'model', v: { keys: ['battery'], f: [0.5], r: [0.01], confidence: 80 }, real: false }],
    model: { keys: ['battery', 'ssd'], f: [0.5, 0.2], r: [0.01, 0.02], confidence: 80 },
    confidence: 80,
  }, 'local-agent', 3000)
  assert.equal(scan.device.model, 'Dell Vostro 15-3510')
  for (const row of hardwareRows(scan)) {
    assert.ok(row.value === null || ['string', 'number'].includes(typeof row.value), row.label.en)
  }
  for (const f of scan.fields) assert.ok(f.value === null || ['string', 'number'].includes(typeof f.value))
  assert.equal(typeof scan.confidence, 'string')
})
test('regression: poisoned canonical payload sanitized on read', () => {
  const scan = normalizeScan({ schema: 'll-scan-v1', kind: 'local-agent', components: {},
    fields: [{ key: 'x', value: { keys: [], f: [], r: [], confidence: 1 }, kind: 'measured' }],
    insights: [{ sev: 'warn', en: { bad: 1 }, ar: 'تنبيه' }], confidence: { keys: [] },
    device: { model: { keys: [], f: [], r: [], confidence: 1 } } }, 'local-agent', 4000)
  assert.equal(scan.fields[0].value, null)
  assert.equal(scan.confidence, 'low')
  assert.equal(scan.device.model, null)
  for (const row of hardwareRows(scan)) assert.ok(row.value === null || ['string', 'number'].includes(typeof row.value))
})
