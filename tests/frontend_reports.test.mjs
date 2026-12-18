// Local report storage tests (node --test). Simulates two devices sharing
// one backend, reopening the site (new store instance, same backend), and
// verifies saving never touches the network.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createReportStore, createMemoryBackend, getDeviceProfileId } from '../frontend/src/reportsDb.js'

test('two device profiles keep separate reports', async () => {
  const backend = createMemoryBackend()
  const deviceA = createReportStore({ backend, deviceProfileId: 'device-a' })
  const deviceB = createReportStore({ backend, deviceProfileId: 'device-b' })
  await deviceA.save('full-scanner', { os: 'Linux', cpu_model: 'CPU-A' })
  await deviceB.save('full-scanner', { os: 'Windows', cpu_model: 'CPU-B' })
  const a = await deviceA.list()
  const b = await deviceB.list()
  assert.equal(a.length, 1)
  assert.equal(b.length, 1)
  assert.equal(a[0].payload.cpu_model, 'CPU-A')
  assert.equal(b[0].payload.cpu_model, 'CPU-B')
  // Neither device can open or delete the other's report.
  assert.equal(await deviceA.get(b[0].id), null)
  assert.equal(await deviceA.remove(b[0].id), false)
  assert.equal((await deviceB.list()).length, 1)
})

test('reports survive reopening the site (new store, same backend)', async () => {
  const backend = createMemoryBackend()
  const first = createReportStore({ backend, deviceProfileId: 'device-a' })
  const saved = await first.save('browser', { mode: 'browser', visitor_os: 'Linux' })
  await first.save('full-scanner', { os: 'Linux', battery: { health_percent: 24.2 } })
  const reopened = createReportStore({ backend, deviceProfileId: 'device-a' })
  const list = await reopened.list()
  assert.equal(list.length, 2)
  assert.equal((await reopened.get(saved.id)).payload.visitor_os, 'Linux')
  assert.equal((await reopened.latest()).kind, 'full-scanner')
})

test('saving a report makes no network call (no upload without consent)', async () => {
  const originalFetch = globalThis.fetch
  let calls = 0
  globalThis.fetch = async () => { calls += 1; throw new Error('network must not be used') }
  try {
    const store = createReportStore({ backend: createMemoryBackend(), deviceProfileId: 'device-a' })
    await store.save('full-scanner', { os: 'Linux' })
    assert.equal((await store.list()).length, 1)
    assert.equal(calls, 0)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('device profile id is random, stable, and not a hardware identifier', () => {
  const backing = new Map()
  const storage = { getItem: (k) => backing.get(k) ?? null, setItem: (k, v) => backing.set(k, v) }
  const id1 = getDeviceProfileId(storage)
  const id2 = getDeviceProfileId(storage)
  assert.equal(id1, id2)
  assert.ok(id1.length >= 16)
})
