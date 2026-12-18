// Local-only report storage (IndexedDB).
//
// Privacy contract:
// - Reports are saved on THIS device/browser only, never uploaded by
//   default. Uploading happens only through the explicit consent flow.
// - Each browser profile gets a random local device-profile id (generated
//   here, stored in localStorage). It is NOT a hardware serial, MAC, or
//   any raw identifier, and it never leaves the device.
// - Reports are tagged with that profile id so different devices/profiles
//   stay separated; reopening the site restores previous reports.

const DB_NAME = 'laptop-longevity'
const STORE = 'reports'
const PROFILE_KEY = 'll-device-profile'

export function getDeviceProfileId(storage = globalThis.localStorage) {
  let id = storage?.getItem(PROFILE_KEY)
  if (!id) {
    id = globalThis.crypto?.randomUUID
      ? globalThis.crypto.randomUUID()
      : `profile-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
    storage?.setItem(PROFILE_KEY, id)
  }
  return id
}

// Pure record builder (testable without a browser).
let recordSeq = 0
export function makeReportRecord(kind, payload, deviceProfileId, now = Date.now()) {
  return {
    seq: ++recordSeq, // stable ordering when createdAt ties (same ms)
    id: globalThis.crypto?.randomUUID
      ? globalThis.crypto.randomUUID()
      : `report-${now}-${Math.random().toString(36).slice(2, 10)}`,
    kind, // 'browser' | 'full-scanner' | 'local-agent'
    deviceProfileId,
    createdAt: now,
    payload,
  }
}

export function filterByDevice(records, deviceProfileId) {
  return (records || [])
    .filter((r) => r.deviceProfileId === deviceProfileId)
    .sort((a, b) => b.createdAt - a.createdAt || (b.seq || 0) - (a.seq || 0))
}

// In-memory backend with the same interface as IndexedDB. Used by tests to
// simulate two devices and reopening the site (new store, same backend).
export function createMemoryBackend() {
  const map = new Map()
  return {
    async put(record) { map.set(record.id, structuredClone(record)) },
    async get(id) { const r = map.get(id); return r ? structuredClone(r) : null },
    async all() { return [...map.values()].map((r) => structuredClone(r)) },
    async delete(id) { map.delete(id) },
  }
}

function createIndexedDbBackend() {
  const open = () => new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(STORE)) {
        const store = db.createObjectStore(STORE, { keyPath: 'id' })
        store.createIndex('deviceProfileId', 'deviceProfileId')
        store.createIndex('createdAt', 'createdAt')
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
  const tx = async (mode, fn) => {
    const db = await open()
    return new Promise((resolve, reject) => {
      const t = db.transaction(STORE, mode)
      const req = fn(t.objectStore(STORE))
      t.oncomplete = () => { db.close(); resolve(req?.result) }
      t.onerror = () => { db.close(); reject(t.error) }
    })
  }
  return {
    put: (record) => tx('readwrite', (s) => s.put(record)),
    get: (id) => tx('readonly', (s) => s.get(id)),
    all: () => tx('readonly', (s) => s.getAll()),
    delete: (id) => tx('readwrite', (s) => s.delete(id)),
  }
}

export function createReportStore({ backend, deviceProfileId } = {}) {
  const store = backend || createIndexedDbBackend()
  const profileId = deviceProfileId || getDeviceProfileId()
  return {
    deviceProfileId: profileId,
    // Saving is local-only. There is deliberately no network call here.
    async save(kind, payload) {
      const record = makeReportRecord(kind, payload, profileId)
      await store.put(record)
      return record
    },
    async list() {
      return filterByDevice(await store.all(), profileId)
    },
    async get(id) {
      const record = await store.get(id)
      return record && record.deviceProfileId === profileId ? record : null
    },
    async latest() {
      const records = await this.list()
      return records[0] || null
    },
    async remove(id) {
      const record = await this.get(id)
      if (record) await store.delete(id)
      return Boolean(record)
    },
  }
}

let defaultStore = null
export function reportStore() {
  if (!defaultStore) defaultStore = createReportStore()
  return defaultStore
}
