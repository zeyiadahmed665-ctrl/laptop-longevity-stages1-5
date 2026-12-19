// One-click local agent: detection, state machine, sequential diagnostics.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  detectLocalAgent, detectCloudStatus, initialAgentState, nextAgentState,
  installerForOs, DIAGNOSTIC_CATEGORIES, DIAGNOSTIC_COMMANDS,
  runDiagnostic, runAllDiagnostics, shutdownAgent,
} from '../frontend/src/api.js'

const jsonRes = (body, ok = true, status = 200) => ({
  ok, status, json: async () => body,
})

test('detectLocalAgent: connected only on a real agent health reply', async () => {
  const good = await detectLocalAgent({
    fetchImpl: async (url) => {
      assert.equal(url, 'http://127.0.0.1:8765/health')
      return jsonRes({ ok: true, scanner: 'laptop-longevity-full-scanner',
        version: '2.1', capabilities: ['scan', 'diagnostics', 'shutdown'],
        diagnostic_categories: ['system'], pairing_required: true })
    },
  })
  assert.equal(good.status, 'connected')
  assert.equal(good.version, '2.1')
  assert.equal(good.pairingRequired, true)

  const wrongService = await detectLocalAgent({
    fetchImpl: async () => jsonRes({ ok: true, scanner: 'something-else' }),
  })
  assert.equal(wrongService.status, 'disconnected')

  const down = await detectLocalAgent({
    fetchImpl: async () => { throw new TypeError('fetch failed') },
  })
  assert.equal(down.status, 'disconnected')
})

test('detectLocalAgent: short timeout reports disconnected, never hangs', async () => {
  const started = Date.now()
  const r = await detectLocalAgent({
    timeoutMs: 50,
    fetchImpl: (url, opts) => new Promise((_, reject) => {
      opts.signal.addEventListener('abort', () => reject(new Error('aborted')))
    }),
  })
  assert.equal(r.status, 'disconnected')
  assert.ok(Date.now() - started < 2000)
})

test('detectCloudStatus: online/offline from health fetch', async () => {
  assert.equal((await detectCloudStatus({
    fetchImpl: async () => jsonRes({ ok: true }),
  })).status, 'online')
  assert.equal((await detectCloudStatus({
    fetchImpl: async () => { throw new Error('offline') },
  })).status, 'offline')
})

test('agent state machine: happy path and invalid transitions ignored', () => {
  let s = initialAgentState
  s = nextAgentState(s, { type: 'CLOUD_ONLINE' })
  s = nextAgentState(s, { type: 'AGENT_CONNECTED' })
  // Scanner cannot start before permission is approved.
  assert.equal(nextAgentState(s, { type: 'SCANNER_STARTED' }).scanner, 'idle')
  s = nextAgentState(s, { type: 'PERMISSION_APPROVED' })
  s = nextAgentState(s, { type: 'SCANNER_STARTED' })
  assert.equal(s.scanner, 'running')
  // Completed only from running.
  assert.equal(nextAgentState(initialAgentState,
    { type: 'SCANNER_COMPLETED' }).scanner, 'idle')
  s = nextAgentState(s, { type: 'SCANNER_COMPLETED' })
  assert.deepEqual([s.cloud, s.agent, s.permission, s.scanner],
    ['online', 'connected', 'approved', 'completed'])
  // Revoke denies; re-approval needs a fresh request first.
  s = nextAgentState(s, { type: 'PERMISSION_REVOKED' })
  assert.equal(s.permission, 'denied')
  assert.equal(nextAgentState(s, { type: 'PERMISSION_APPROVED' }).permission, 'denied')
  s = nextAgentState(s, { type: 'PERMISSION_REQUESTED' })
  assert.equal(nextAgentState(s, { type: 'PERMISSION_APPROVED' }).permission, 'approved')
  // Disconnect mid-run fails the scanner truthfully.
  let r = { ...initialAgentState, agent: 'connected', permission: 'approved' }
  r = nextAgentState(r, { type: 'SCANNER_STARTED' })
  r = nextAgentState(r, { type: 'AGENT_DISCONNECTED' })
  assert.equal(r.scanner, 'failed')
})

test('installerForOs picks the right per-OS installer', () => {
  assert.equal(installerForOs('Windows').file, 'install-agent-windows.bat')
  assert.equal(installerForOs('macOS').file, 'install-agent-macos.command')
  assert.equal(installerForOs('Linux').file, 'install-agent-linux.sh')
  assert.match(installerForOs('Windows').installDir, /LOCALAPPDATA/)
})

test('diagnostic categories and exact commands exist for every OS', () => {
  assert.deepEqual(DIAGNOSTIC_CATEGORIES.map((c) => c.id),
    ['system', 'cpu', 'ram', 'gpu', 'storage', 'smart', 'battery', 'temps'])
  for (const os of ['linux', 'windows', 'macos']) {
    for (const { id } of DIAGNOSTIC_CATEGORIES) {
      assert.ok(DIAGNOSTIC_COMMANDS[os][id]?.length > 2, `${os}/${id}`)
      assert.ok(!DIAGNOSTIC_COMMANDS[os][id].includes('sudo'))
    }
  }
})

test('runDiagnostic without approval never calls the agent', async () => {
  let called = false
  const r = await runDiagnostic('tok', 'cpu', false, {
    fetchImpl: async () => { called = true },
  })
  assert.equal(r.status, 'permission-denied')
  assert.equal(called, false)
})

test('runAllDiagnostics runs sequentially with per-category progress', async () => {
  const order = []
  const progress = []
  const results = await runAllDiagnostics('tok', {
    onProgress: (id, status) => progress.push(`${id}:${status}`),
    fetchImpl: async (url, opts) => {
      assert.equal(url, 'http://127.0.0.1:8765/diagnostic')
      assert.equal(opts.headers['X-Pairing-Token'], 'tok')
      const { id, approved } = JSON.parse(opts.body)
      assert.equal(approved, true)
      order.push(id)
      // One unavailable category must not stop the rest.
      return jsonRes({ id, status: id === 'smart' ? 'unavailable' : 'measured' })
    },
  })
  assert.deepEqual(order, DIAGNOSTIC_CATEGORIES.map((c) => c.id))
  assert.equal(results.length, 8)
  assert.equal(results.find((r) => r.id === 'smart').status, 'unavailable')
  assert.ok(progress.includes('system:running') && progress.includes('temps:measured'))
})

test('runAllDiagnostics throws on a bad pairing token', async () => {
  await assert.rejects(
    runAllDiagnostics('wrong', {
      fetchImpl: async () => jsonRes({ detail: 'invalid' }, false, 401),
    }),
    /Invalid pairing token/)
})

test('shutdownAgent is best-effort boolean', async () => {
  assert.equal(await shutdownAgent('tok', {
    fetchImpl: async () => jsonRes({ ok: true }),
  }), true)
  assert.equal(await shutdownAgent('tok', {
    fetchImpl: async () => { throw new Error('down') },
  }), false)
})

import { oneClickConnect, pairWithAgent, agentProtocolUrl, readTokenFromFragment, makePairNonce } from '../frontend/src/api.js'

test('oneClickConnect: protocol launch + poll + auto-pair, no paste', async () => {
  const opened = []
  let healthCalls = 0
  const fetchImpl = async (url, opts = {}) => {
    if (url.endsWith('/health')) {
      healthCalls++
      if (healthCalls < 2) throw new TypeError('down')
      return jsonRes({ ok: true, scanner: 'laptop-longevity-full-scanner', version: '2.2' })
    }
    if (url.endsWith('/pair')) {
      assert.equal(JSON.parse(opts.body).nonce, 'nonce-1234567890abcdef')
      return jsonRes({ ok: true, token: 'paired-token' })
    }
    throw new Error(url)
  }
  const r = await oneClickConnect({ fetchImpl, nonce: 'nonce-1234567890abcdef',
    openImpl: (u) => opened.push(u), sleep: async () => {}, attempts: 5 })
  assert.equal(r.token, 'paired-token')
  assert.deepEqual(opened, ['laptop-longevity://start?nonce=nonce-1234567890abcdef'])
})

test('oneClickConnect: not installed -> agent-not-installed code', async () => {
  await assert.rejects(
    oneClickConnect({ fetchImpl: async () => { throw new TypeError('down') },
      openImpl: () => {}, sleep: async () => {}, attempts: 2 }),
    (e) => e.code === 'agent-not-installed')
})

test('protocol url, nonce and fragment token helpers', () => {
  assert.equal(agentProtocolUrl('a b'), 'laptop-longevity://start?nonce=a%20b')
  assert.match(makePairNonce(), /^[a-z0-9]{40}$/)
  assert.equal(readTokenFromFragment('#agent-token=abc-123_X'), 'abc-123_X')
  assert.equal(readTokenFromFragment('#other'), '')
})
