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
  assert.deepEqual(scan.health.measuredComponents.sort(), ['battery', 'ram', 'storage'])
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
