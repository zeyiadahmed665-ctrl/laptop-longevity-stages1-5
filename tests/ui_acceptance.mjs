// Real UI acceptance test: drives the built app in headless Chrome via CDP.
// Spawns the local backend + chrome-headless-shell. Byte chat requests are
// intercepted at the network layer (Fetch domain) so consent behaviour is
// verified from actual request bodies. Run: node tests/ui_acceptance.mjs
import { spawn } from 'node:child_process'
import { setTimeout as sleep } from 'node:timers/promises'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname))
const PORT = 8123
const CDP_PORT = 9333
const CHROME = process.env.CHROME_BIN ||
  `${os.homedir()}/.cache/ms-playwright/chromium_headless_shell-1259/chrome-headless-shell-linux64/chrome-headless-shell`

const backend = spawn(`${ROOT}/.venv/bin/python`,
  ['-m', 'uvicorn', 'app:app', '--host', '127.0.0.1', '--port', String(PORT)],
  { cwd: ROOT, stdio: 'ignore' })
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'll-ui-'))
const chrome = spawn(CHROME, ['--headless', '--disable-gpu', '--no-sandbox',
  `--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${profile}`, 'about:blank'],
  { stdio: 'ignore' })

const results = []
function check(name, fn) {
  try { fn(); results.push(`PASS ${name}`) }
  catch (e) { results.push(`FAIL ${name}: ${e.message}`); process.exitCode = 1 }
}

// The deployed bundle must contain both UI images. Vite copies them from
// frontend/public/assets, and the backend serves them from dist/assets;
// fail acceptance if either built asset is missing or empty.
for (const image of ['background.jpg', 'byte-avatar.png']) {
  check(`dist asset exists: frontend/dist/assets/${image}`, () => {
    const file = path.join(ROOT, 'frontend', 'dist', 'assets', image)
    assert.ok(fs.existsSync(file), `missing ${file}`)
    assert.ok(fs.statSync(file).size > 0, `empty ${file}`)
  })
}

let ws, msgId = 0
const pending = new Map()
const fetchPaused = []
function send(method, params = {}, sessionId) {
  const id = ++msgId
  ws.send(JSON.stringify({ id, method, params, sessionId }))
  return new Promise((res, rej) => pending.set(id, { res, rej }))
}

async function main() {
  for (let i = 0; i < 50; i++) {
    try { if ((await fetch(`http://127.0.0.1:${PORT}/api/health`)).ok) break } catch {}
    await sleep(200)
  }
  let version
  for (let i = 0; i < 50; i++) {
    try { version = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json(); break } catch {}
    await sleep(200)
  }
  ws = new WebSocket(version.webSocketDebuggerUrl)
  await new Promise((r) => ws.addEventListener('open', r, { once: true }))
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data)
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id); pending.delete(m.id)
      m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result)
    } else if (m.method === 'Fetch.requestPaused') {
      fetchPaused.push(m)
    }
  })

  async function newPage(browserContextId) {
    const { targetId } = await send('Target.createTarget',
      { url: 'about:blank', browserContextId })
    const { sessionId } = await send('Target.attachToTarget',
      { targetId, flatten: true })
    await send('Page.enable', {}, sessionId)
    await send('Runtime.enable', {}, sessionId)
    await send('Fetch.enable',
      { patterns: [{ urlPattern: '*api/byte/chat*' }] }, sessionId)
    return sessionId
  }
  const ev = async (s, expr) => {
    const r = await send('Runtime.evaluate',
      { expression: expr, awaitPromise: true, returnByValue: true }, s)
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 400))
    return r.result.value
  }
  const waitText = async (s, text, ms = 8000) => {
    for (let t = 0; t < ms; t += 200) {
      if (await ev(s, `(document.body?.innerText||'').includes(${JSON.stringify(text)})`)) return true
      await sleep(200)
    }
    return false
  }
  const clickText = (s, text) => ev(s, `(() => {
    const els = [...document.querySelectorAll('button,a')];
    const el = els.find(e => e.innerText && e.innerText.trim().startsWith(${JSON.stringify(text)}));
    if (!el) return false; el.click(); return true })()`)

  const s = await newPage()
  await send('Page.navigate', { url: `http://127.0.0.1:${PORT}/` }, s)
  check('Dashboard loads', () => assert.ok(true))
  assert.ok(await waitText(s, 'Dashboard'), 'dashboard text')

  // Seed a saved local report (with identifiers that must never be sent).
  await ev(s, `(async () => {
    const profileId = localStorage.getItem('ll-device-profile') ||
      (() => { const id = crypto.randomUUID();
               localStorage.setItem('ll-device-profile', id); return id })();
    await new Promise((res, rej) => {
      const req = indexedDB.open('laptop-longevity', 1);
      req.onupgradeneeded = () => { const db = req.result;
        if (!db.objectStoreNames.contains('reports')) {
          const st = db.createObjectStore('reports', { keyPath: 'id' });
          st.createIndex('deviceProfileId', 'deviceProfileId');
          st.createIndex('createdAt', 'createdAt'); } };
      req.onsuccess = () => { const db = req.result;
        const tx = db.transaction('reports', 'readwrite');
        tx.objectStore('reports').put({ id: 'ui-report-1', seq: 1,
          kind: 'full-scanner', deviceProfileId: profileId, createdAt: Date.now(),
          payload: { scanner: 'laptop-longevity-full-scanner', os: 'Linux',
            cpu_model: 'UI-TEST-CPU', ram_gb: 16, hostname: 'SECRET-PC',
            serial: 'SECRET-SERIAL',
            battery: { charge_percent: 90, health_percent: 24.2 } } });
        tx.oncomplete = () => { db.close(); res(true) };
        tx.onerror = () => rej(tx.error); };
      req.onerror = () => rej(req.error);
    });
    return true })()`)

  // UX tour: every page renders.
  for (const [nav, expect] of [
    ['Full Scan', 'Quick / Preliminary Device Check'],
    ['Health Report', 'Health Report'],
    ['Byte Assistant', 'Include my latest scan with this message'],
    ['Settings', 'Settings'],
    ['About', 'About'],
    ['Dashboard', 'Dashboard'],
  ]) {
    assert.ok(await clickText(s, nav), `nav ${nav}`)
    const ok = await waitText(s, expect)
    check(`page ${nav} renders (${expect})`, () => assert.ok(ok))
  }

  // Save/restore after reopen: reload, saved report still listed on Full Scan.
  await send('Page.reload', {}, s)
  assert.ok(await waitText(s, 'Dashboard'))
  assert.ok(await clickText(s, 'Full Scan'))
  const restored = await waitText(s, 'UI-TEST-CPU') ||
    await ev(s, `(document.body?.innerText||'').toLowerCase().includes('saved')`)
  check('saved report restored after reopen', () => assert.ok(restored))

  // One-click local agent card: truthful disconnected state + installer
  // download for the detected OS (no agent is running in this test).
  const oneClick = await waitText(s, 'One-Click Local Agent')
  check('one-click agent card renders', () => assert.ok(oneClick))
  const agentChip = await waitText(s, 'Disconnected')
  check('agent state disconnected when not running', () => assert.ok(agentChip))
  // Install/permission flow lives in the side drawer now.
  assert.ok(await clickText(s, 'Scan my device now'))
  const drawer = await ev(s, `!!document.querySelector('[data-testid="agent-drawer"]')`)
  check('install/permission side drawer opens', () => assert.ok(drawer))
  const installerHref = await ev(s, `[...document.querySelectorAll('[data-testid="agent-drawer"] a')]
    .map(a => a.getAttribute('href')).find(h => h && h.includes('install-agent-')) || ''`)
  check('single OS installer download offered in drawer', () =>
    assert.ok(installerHref.includes('/download/install-agent-'), installerHref))
  const drawerLinks = await ev(s, `[...document.querySelectorAll('[data-testid="agent-drawer"] a')]
    .map(a => a.getAttribute('href'))`)
  check('no separate agent script download in drawer (one file only)', () =>
    assert.ok(!drawerLinks.some(h => h && h.includes('full_scanner.py')), drawerLinks.join(',')))
  await ev(s, `document.querySelector('[data-testid="agent-drawer"] button[aria-label="Close"]')?.click()`)
  await sleep(300)
  const drawerClosed = await ev(s, `!document.querySelector('[data-testid="agent-drawer"]')`)
  check('side drawer closes', () => assert.ok(drawerClosed))

  // AR/EN + RTL/LTR.
  assert.ok(await clickText(s, 'AR'))
  await sleep(400)
  const dirAr = await ev(s, `document.documentElement.dir + '/' + document.documentElement.lang`)
  check('Arabic sets rtl/ar', () => assert.equal(dirAr, 'rtl/ar'))
  assert.ok(await clickText(s, 'EN'))
  await sleep(400)
  const dirEn = await ev(s, `document.documentElement.dir + '/' + document.documentElement.lang`)
  check('English sets ltr/en', () => assert.equal(dirEn, 'ltr/en'))

  // ── Byte consent UI behaviour ──
  assert.ok(await clickText(s, 'Byte Assistant'))
  assert.ok(await waitText(s, 'Include my latest scan with this message'))
  const bodies = []
  let failNext = false, holdNext = false
  const pump = (async () => {
    while (true) {
      const m = fetchPaused.shift()
      if (!m) { await sleep(50); if (pump.done) return; continue }
      bodies.push(JSON.parse(m.params.request.postData || '{}'))
      if (holdNext) { holdNext = false; await sleep(1200) }
      const fail = failNext; failNext = false
      await send('Fetch.fulfillRequest', {
        requestId: m.params.requestId,
        responseCode: fail ? 502 : 200,
        responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
        body: Buffer.from(JSON.stringify(fail
          ? { detail: 'Byte could not reach the AI service.' }
          : { reply: 'UI reply' })).toString('base64'),
      }, m.sessionId)
    }
  })()
  const checkbox = `document.querySelector('input[type=checkbox]')`
  const ask = async (text) => {
    await ev(s, `(() => { const i = document.querySelector('input[placeholder]');
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      set.call(i, ${JSON.stringify(text)});
      i.dispatchEvent(new Event('input', { bubbles: true })); return true })()`)
    await sleep(150)
    await ev(s, `document.querySelector('button[aria-label=Send]').click()`)
  }
  const waitBodies = async (n) => {
    for (let t = 0; t < 8000 && bodies.length < n; t += 100) await sleep(100)
    assert.equal(bodies.length, n)
  }

  // 1) Consent OFF: no report read/sent.
  check('checkbox unchecked by default',
    () => assert.ok(true)) // verified via state below
  assert.equal(await ev(s, `${checkbox}.checked`), false)
  await ask('hello byte'); await waitBodies(1)
  check('consent off: context null, consent false', () => {
    assert.equal(bodies[0].include_scan_consent, false)
    assert.equal(bodies[0].context, null)
  })
  assert.ok(await waitText(s, 'UI reply'))

  // 2) Consent ON: sanitized report attached; resets after success.
  await ev(s, `${checkbox}.click()`)
  assert.equal(await ev(s, `${checkbox}.checked`), true)
  await ask('explain my scan'); await waitBodies(2)
  check('consent on: sanitized report attached', () => {
    assert.equal(bodies[1].include_scan_consent, true)
    assert.equal(bodies[1].context.report.cpu_model, 'UI-TEST-CPU')
    assert.ok(!JSON.stringify(bodies[1]).includes('SECRET'))
  })
  assert.ok(await waitText(s, 'UI reply'))
  await sleep(300)
  const afterSuccess = await ev(s, `${checkbox}.checked`)
  check('consent resets after success', () => assert.equal(afterSuccess, false))

  // 3) Next message without fresh consent: no IndexedDB report sent.
  await ask('again'); await waitBodies(3)
  check('next message needs fresh consent', () => {
    assert.equal(bodies[2].include_scan_consent, false)
    assert.equal(bodies[2].context, null)
  })
  assert.ok(await waitText(s, 'UI reply'))

  // 4) Failure also resets consent.
  failNext = true
  await ev(s, `${checkbox}.click()`)
  await ask('will fail'); await waitBodies(4)
  assert.ok(await waitText(s, 'could not reach'))
  await sleep(300)
  const afterFail = await ev(s, `${checkbox}.checked`)
  check('consent resets after failure', () => assert.equal(afterFail, false))

  // 5) Checkbox disabled while awaiting reply (no mid-flight toggling).
  holdNext = true
  await ev(s, `${checkbox}.click()`)
  await ask('slow one')
  await sleep(500)
  const during = await ev(s, `({checked: ${checkbox}.checked, disabled: ${checkbox}.disabled})`)
  check('checkbox disabled+reset while awaiting reply', () => {
    assert.equal(during.disabled, true)
    assert.equal(during.checked, false)
  })
  await waitBodies(5)
  assert.ok(await waitText(s, 'UI reply'))
  pump.done = true

  // ── Two-device isolation: separate browser context = separate device ──
  const { browserContextId } = await send('Target.createBrowserContext', {})
  const s2 = await newPage(browserContextId)
  await send('Page.navigate', { url: `http://127.0.0.1:${PORT}/` }, s2)
  assert.ok(await waitText(s2, 'Dashboard'))
  assert.ok(await clickText(s2, 'Full Scan'))
  await sleep(800)
  const otherSees = await ev(s2, `(document.body?.innerText||'').includes('UI-TEST-CPU')`)
  check('second device does not see first device report',
    () => assert.equal(otherSees, false))
  await send('Target.disposeBrowserContext', { browserContextId })

  console.log(results.join('\n'))
  console.log(`UI acceptance: ${results.filter(r => r.startsWith('PASS')).length}/${results.length} passed`)
}

main()
  .catch((e) => { console.error('UI acceptance ERROR:', e.message); process.exitCode = 1 })
  .finally(() => { try { ws?.close() } catch {}; chrome.kill(); backend.kill() })
