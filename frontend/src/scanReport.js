// Canonical scan report: ONE structure every page reads.
//
// Dashboard, Full Scan, Health Report and Byte all consume the latest
// saved record normalized through here, so they can never show different
// values/scores for the same scan. Legacy payloads (raw Full Scanner v2,
// preliminary browser scan, local-agent analysis) are normalized on read;
// new scans are saved already canonical.
//
// Health methodology (honest by construction) — three separate categories:
// - Hardware HEALTH indicators: measured battery health, disk wear, SMART.
//   Only these may contribute to the Overall Health Score.
// - Capacity/performance indicators: RAM capacity, free storage space.
//   Measured, displayed with their own indicator score/warning, but they
//   are NOT hardware health and never count toward Overall Health.
// - Operating conditions: measured CPU/GPU temperature at scan time.
//   Context for the moment, not a long-term diagnosis, never counted.
// - Overall Health needs >= 2 measured health indicators; otherwise null
//   with `insufficient` true instead of a made-up number.
// - No thermal-paste / fan / silicon lifespan predictions are produced:
//   those cannot be measured by this app.
import { reportStore } from './reportsDb.js'

export const SCAN_SCHEMA = 'll-scan-v1'

const clamp = (v, lo = 0, hi = 100) => Math.min(hi, Math.max(lo, v))
const num = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
// Stable display value: unknown placeholders are never a card value.
export const cleanValue = (v) => (typeof v !== 'string' || !v.trim() || /^(غير معروف|غير متاح|unknown|unavailable)$/i.test(v.trim()) ? null : v)
// Only primitives may ever reach React children (React error #31 guard).
export const primitiveValue = (v) => (typeof v === 'string' && v.trim() ? v
  : typeof v === 'number' && Number.isFinite(v) ? v : null)
const strOrNull = (v) => (typeof v === 'string' && v.trim() ? v : null)
export const coresValue = (n, lang) => n ? (lang==='ar' ? `${n} أنوية` : `${n} cores`) : null

export function statusOf(score) {
  if (score == null) return 'unavailable'
  return score >= 70 ? 'ok' : score >= 45 ? 'warn' : 'crit'
}

function interp(points, x) {
  if (x <= points[0][0]) return points[0][1]
  for (let i = 1; i < points.length; i++) {
    if (x <= points[i][0]) {
      const [x0, y0] = points[i - 1]; const [x1, y1] = points[i]
      return y0 + ((y1 - y0) * (x - x0)) / (x1 - x0)
    }
  }
  return points[points.length - 1][1]
}

export const batteryScore = (health) =>
  health == null ? null : clamp(100 - 60 * (Math.log(100 / Math.max(health, 1)) / Math.log(100 / 70)))
export const wearScore = (wear) => (wear == null ? null : clamp(100 - 60 * (wear / 90)))
export const freeScore = (freePct) =>
  freePct == null ? null : interp([[0, 10], [5, 35], [10, 60], [15, 80], [25, 95], [50, 100]], freePct)
export const ramScore = (gb) =>
  gb == null ? null : interp([[2, 20], [4, 35], [8, 60], [12, 75], [16, 90], [32, 100]], gb)
export const tempScore = (c) =>
  c == null ? null : interp([[40, 100], [60, 95], [70, 85], [80, 65], [90, 40], [100, 15]], c)

const WEIGHTS = { battery: 0.55, storage: 0.45 }
export const CATEGORY = { battery: 'health', storage: 'health', ram: 'capacity', cpu: 'operating-condition', gpu: 'operating-condition' }

// components: {key: {value, score, kind, basis:{en,ar}, note}}
export function computeHealth(components) {
  const entries = Object.entries(components || {})
  const measured = entries.filter(([key, c]) =>
    WEIGHTS[key] !== undefined && (c?.category || CATEGORY[key]) === 'health' &&
    c?.kind === 'measured' && num(c.score) != null)
  const basis = measured.map(([key, c]) => ({ component: key, score: Math.round(c.score), basis: c.basis }))
  const excluded = entries
    .filter(([key, c]) => c && (c.category || CATEGORY[key]) !== 'health' && c.score != null)
    .map(([key, c]) => ({ component: key, category: c.category || CATEGORY[key] }))
  if (measured.length < 2) {
    return {
      score: null, status: 'unavailable', insufficient: true, basis, excluded,
      measuredComponents: measured.map(([k]) => k),
      healthIndicators: measured.map(([k]) => k),
      explanation: {
        en: 'Not enough measured hardware-health indicators for an Overall Health Score (needs at least two of: battery health, disk wear, SMART). RAM capacity, free space and temperature are shown separately and do not count as health.',
        ar: 'لا توجد مؤشرات صحة هاردوير مقاسة كافية لدرجة صحة عامة (يلزم اثنان على الأقل من: صحة البطارية، استهلاك القرص، SMART). سعة الرامات والمساحة الفارغة والحرارة تُعرض منفصلة ولا تُحسب صحة.',
      },
    }
  }
  const tw = measured.reduce((s, [k]) => s + WEIGHTS[k], 0)
  const score = Math.round(measured.reduce((s, [k, c]) => s + WEIGHTS[k] * c.score, 0) / tw)
  return {
    score, status: statusOf(score), insufficient: false, basis, excluded,
    measuredComponents: measured.map(([k]) => k),
    healthIndicators: measured.map(([k]) => k),
    explanation: {
      en: `Overall Health from measured hardware-health indicators only (${measured.map(([k]) => k).join(', ')}). RAM capacity/free space (capacity) and temperature (operating condition) are excluded.`,
      ar: `الصحة العامة من مؤشرات صحة الهاردوير المقاسة فقط (${measured.map(([k]) => k).join('، ')}). سعة الرامات/المساحة الفارغة (سعة) والحرارة (حالة تشغيل) مستبعدة.`,
    },
  }
}

function insightsFor(c) {
  const insights = []; const recommendations = []
  const add = (sev, en, ar, recEn, recAr) => {
    insights.push({ sev, en, ar })
    if (recEn) recommendations.push({ en: recEn, ar: recAr })
  }
  const bh = c.battery?.healthPercent
  if (bh != null && bh <= 70) add('crit',
    `Battery health ${bh}% is at/below the 70% replacement threshold.`,
    `صحة البطارية ${bh}% عند أو أقل من حد الاستبدال 70%.`,
    'Replace the battery as soon as possible; keep a backup of important files.',
    'استبدل البطارية في أقرب وقت، واحتفظ بنسخة احتياطية من ملفاتك المهمة.')
  else if (bh != null && bh < 85) add('warn',
    `Battery health ${bh}% shows noticeable wear.`, `صحة البطارية ${bh}% تُظهر تآكلًا ملحوظًا.`,
    'Limit charging to 80% if supported and avoid high heat.',
    'حدّد الشحن عند 80% إن أمكن وتجنب الحرارة العالية.')
  if (c.storage?.smartOk === false) add('crit',
    'SMART reports a disk problem (failure predicted).', 'SMART يفيد بوجود مشكلة في القرص (فشل متوقع).',
    'Back up immediately and replace the disk.', 'انسخ ملفاتك فورًا واستبدل القرص.')
  if (c.storage?.wearPercent != null && c.storage.wearPercent >= 80) add('warn',
    `Disk wear is ${c.storage.wearPercent}% of rated life.`, `استهلاك القرص ${c.storage.wearPercent}% من عمره المقدر.`,
    'Back up now and plan a disk replacement.', 'خذ نسخة احتياطية الآن وخطط لاستبدال القرص.')
  if (c.storage?.freePct != null && c.storage.freePct < 10) add('warn',
    'Storage is over 90% full.', 'التخزين ممتلئ بأكثر من 90%.',
    'Free up space or move large files; a nearly full SSD slows down and wears faster.',
    'حرّر مساحة أو انقل الملفات الكبيرة؛ امتلاء SSD يبطئه ويزيد تآكله.')
  if (c.ram?.gb != null && c.ram.kind === 'measured' && c.ram.gb < 8) add('warn',
    `RAM is ${c.ram.gb} GB, under 8 GB.`, `الرامات ${c.ram.gb}GB، أقل من 8GB.`,
    'Upgrading RAM (if the model allows) is usually the cheapest speed improvement.',
    'ترقية الرامات (إن سمح الموديل) عادة أرخص تحسين للسرعة.')
  if (c.cpu?.tempC != null && c.cpu.tempC >= 90) add('crit',
    `CPU temperature is ${c.cpu.tempC}°C, very high.`, `حرارة المعالج ${c.cpu.tempC}° مئوية، مرتفعة جدًا.`,
    'Clean fans/vents and consider new thermal paste.', 'نضّف المراوح والمداخل وفكّر في تغيير المعجون الحراري.')
  else if (c.cpu?.tempC != null && c.cpu.tempC >= 80) add('warn',
    `CPU temperature is ${c.cpu.tempC}°C, high under load.`, `حرارة المعالج ${c.cpu.tempC}° مئوية، مرتفعة.`,
    'Check vents/fans for dust and improve airflow.', 'افحص المداخل والمراوح من الغبار وحسّن التهوية.')
  return { insights, recommendations }
}

function finish({ kind, scannedAt, device, components, fields, unavailable, unavailableReasons, raw }) {
  const health = computeHealth(components)
  const { insights, recommendations } = insightsFor(components)
  const measuredN = (fields || []).filter((f) => f.kind === 'measured').length
  return {
    schema: SCAN_SCHEMA, kind, scannedAt: scannedAt || null,
    device: device || {}, components, fields: fields || [],
    health, score: health.score, status: health.status,
    insights, recommendations,
    unavailable: unavailable || [], unavailableReasons: unavailableReasons || {},
    measuredPct: fields?.length ? Math.round((100 * measuredN) / fields.length) : null,
    confidence: health.insufficient ? 'low' : measuredN >= 6 ? 'high' : 'medium',
    raw: raw || null,
  }
}

const comp = (key, value, score, kind, basisEn, basisAr, extra = {}) => ({
  key, value: value ?? null, score: score == null ? null : Math.round(score),
  status: statusOf(score), kind,
  category: CATEGORY[key] || 'capacity', countsTowardHealth: CATEGORY[key] === 'health',
  basis: { en: basisEn, ar: basisAr }, ...extra,
})

// ── Full Scanner v2 raw report ──────────────────────────────────────────
export function normalizeFullScanner(rep, scannedAt) {
  const bat = rep.battery || {}; const disk = rep.disk || {}
  const freePct = rep.storage_total_gb && rep.storage_free_gb != null
    ? Math.round((100 * rep.storage_free_gb) / rep.storage_total_gb) : null
  // Storage HEALTH = wear/SMART only; free space is a capacity warning.
  const storageScore = disk.smart_ok === false ? 10 : wearScore(num(disk.wear_percent))
  const components = {
    cpu: comp('cpu', cleanValue(rep.cpu_model) || (rep.cpu_cores_logical ? `${rep.cpu_cores_logical} cores` : null), tempScore(num(rep.cpu_temp_c)),
      rep.cpu_model || rep.cpu_temp_c != null ? 'measured' : 'unavailable',
      rep.cpu_temp_c != null ? `measured CPU temperature ${rep.cpu_temp_c}°C (operating condition at scan time, not long-term health)` : 'CPU model/cores measured; temperature unavailable',
      rep.cpu_temp_c != null ? `حرارة معالج مقاسة ${rep.cpu_temp_c}° (حالة تشغيل لحظة الفحص، ليست صحة طويلة المدى)` : 'الموديل/الأنوية مقاسة؛ الحرارة غير متاحة',
      { model: rep.cpu_model || null, coresLogical: rep.cpu_cores_logical ?? null,
        coresPhysical: rep.cpu_cores_physical ?? null, tempC: num(rep.cpu_temp_c) }),
    ram: comp('ram', rep.ram_gb != null ? `${rep.ram_gb} GB` : null, ramScore(num(rep.ram_gb)),
      rep.ram_gb != null ? 'measured' : 'unavailable',
      'measured RAM capacity — capacity/performance indicator, not RAM hardware health', 'سعة رامات مقاسة — مؤشر سعة/أداء، ليست صحة رامات', { gb: num(rep.ram_gb), ramType: rep.ram_type || null, ramSpeed: rep.ram_speed_mhz ?? null, ramModules: rep.ram_modules ?? null }),
    storage: comp('storage',
      rep.storage_total_gb ? `${rep.storage_free_gb ?? '—'} / ${rep.storage_total_gb} GB free` : null,
      storageScore, storageScore != null ? 'measured' : 'unavailable',
      disk.smart_ok === false ? 'SMART failure predicted'
        : disk.wear_percent != null ? `measured disk wear ${disk.wear_percent}%`
        : 'disk wear/SMART unavailable — free space below is capacity only, not disk health',
      disk.smart_ok === false ? 'SMART يتوقع فشل القرص'
        : disk.wear_percent != null ? `استهلاك قرص مقاس ${disk.wear_percent}%`
        : 'استهلاك/SMART القرص غير متاح — المساحة الفارغة سعة فقط وليست صحة قرص',
      { freePct, capacityScore: freeScore(freePct), capacityWarning: freePct != null && freePct < 10, wearPercent: num(disk.wear_percent), smartOk: disk.smart_ok ?? null,
        totalGb: num(rep.storage_total_gb), freeGb: num(rep.storage_free_gb), disk }),
    battery: comp('battery',
      bat.health_percent != null ? `${bat.health_percent}% health` : bat.charge_percent != null ? `${bat.charge_percent}% charge` : null,
      batteryScore(num(bat.health_percent)),
      bat.health_percent != null ? 'measured' : bat.charge_percent != null ? 'estimated' : 'unavailable',
      bat.health_percent != null ? `measured battery health ${bat.health_percent}% (70% = replacement threshold)`
        : 'battery health unavailable; charge alone is not a health score',
      bat.health_percent != null ? `صحة بطارية مقاسة ${bat.health_percent}% (70% حد الاستبدال)`
        : 'صحة البطارية غير متاحة؛ الشحن وحده ليس درجة صحة',
      { healthPercent: num(bat.health_percent), chargePercent: num(bat.charge_percent),
        cycles: bat.cycles ?? null, plugged: bat.plugged ?? null, statusText: bat.status || null }),
    gpu: comp('gpu', cleanValue((rep.gpus || []).map((g) => g.name).filter(Boolean).join(' + ')) || null,
      tempScore(num(rep.gpus?.[0]?.temp_c)),
      (rep.gpus || []).length ? 'measured' : 'unavailable',
      'GPU name measured; temperature is an operating condition only', 'اسم كارت الشاشة مقاس؛ الحرارة حالة تشغيل فقط',
      { gpus: rep.gpus || [] }),
  }
  // CPU/RAM identity without a measured score basis must not count overall.
  if (components.cpu.tempC == null) { components.cpu.score = null; components.cpu.status = 'unavailable' }
  const fields = [
    { key: 'os', value: [rep.os, rep.os_release].filter(Boolean).join(' ') || null, kind: rep.os ? 'measured' : 'unavailable' },
    { key: 'cpu_model', value: rep.cpu_model || null, kind: rep.cpu_model ? 'measured' : 'unavailable' },
    { key: 'cores', value: rep.cpu_cores_logical ?? null, kind: rep.cpu_cores_logical ? 'measured' : 'unavailable' },
    { key: 'ram_gb', value: num(rep.ram_gb), kind: rep.ram_gb != null ? 'measured' : 'unavailable' },
    { key: 'gpu', value: components.gpu.value, kind: components.gpu.kind },
    { key: 'storage_free_gb', value: num(rep.storage_free_gb), kind: rep.storage_free_gb != null ? 'measured' : 'unavailable' },
    { key: 'disk_smart_wear', value: num(disk.wear_percent), kind: disk.wear_percent != null || disk.smart_ok != null ? 'measured' : 'unavailable' },
    { key: 'battery_health_percent', value: num(bat.health_percent), kind: bat.health_percent != null ? 'measured' : 'unavailable' },
    { key: 'battery_charge_percent', value: num(bat.charge_percent), kind: bat.charge_percent != null ? 'measured' : 'unavailable' },
    { key: 'cpu_temperature', value: num(rep.cpu_temp_c), kind: rep.cpu_temp_c != null ? 'measured' : 'unavailable' },
  ]
  return finish({
    kind: 'full-scanner', scannedAt,
    device: { os: rep.os || null, osRelease: rep.os_release || null, arch: rep.arch || null, model: rep.model || null },
    components, fields,
    unavailable: rep.unavailable || fields.filter((f) => f.kind === 'unavailable').map((f) => f.key),
    unavailableReasons: rep.unavailable_reasons || {}, raw: rep,
  })
}

// ── Preliminary browser scan ────────────────────────────────────────────
export function normalizeBrowserScan(rep, scannedAt) {
  const v = rep.visitor || {}
  const field = (k) => (rep.fields || []).find((f) => f.key === k)?.value ?? null
  const cores = v.cores ?? field('cores'); const ramGb = v.memory_gb ?? field('ram_gb')
  const gpu = v.gpu || field('gpu'); const charge = v.battery_percent ?? field('battery_charge_percent')
  const components = {
    cpu: comp('cpu', cores ? `${cores} cores` : null, null,
      cores ? 'measured' : 'unavailable',
      'browser-reported cores; CPU model/temperature unavailable, so no CPU score',
      'أنوية من المتصفح؛ موديل/حرارة المعالج غير متاحة فلا درجة', { coresLogical: cores ?? null, tempC: null }),
    ram: comp('ram', ramGb != null ? `~${ramGb} GB (estimated)` : null, ramScore(num(ramGb)),
      ramGb != null ? 'estimated' : 'unavailable',
      'browser-capped RAM capacity estimate (capacity indicator, never health)',
      'تقدير سعة رامات من المتصفح (مؤشر سعة، ليس صحة أبدًا)', { gb: num(ramGb) }),
    storage: comp('storage', null, null, 'unavailable',
      'browser storage quota is not disk size/health', 'حصة تخزين المتصفح ليست حجم/صحة القرص',
      { freePct: null, wearPercent: null, smartOk: null }),
    battery: comp('battery', charge != null ? `${charge}% charge` : null, null,
      charge != null ? 'estimated' : 'unavailable',
      'charge measured by browser; health unavailable, so no battery score',
      'الشحن من المتصفح؛ الصحة غير متاحة فلا درجة بطارية',
      { healthPercent: null, chargePercent: num(charge) }),
    gpu: comp('gpu', gpu || null, null, gpu ? 'measured' : 'unavailable',
      gpu ? 'browser-reported GPU name' : 'GPU unavailable from browser — browser did not expose a GPU name', gpu ? 'اسم كارت الشاشة من المتصفح' : 'غير متاح من المتصفح — المتصفح لم يُظهر اسم كارت الشاشة', { gpus: gpu ? [{ name: gpu }] : [] }),
  }
  return finish({
    kind: 'browser', scannedAt,
    device: { os: rep.visitor_os || v.visitor_os || null },
    components, fields: rep.fields || [],
    unavailable: rep.unavailable || ['battery health', 'disk SMART/wear', 'CPU model', 'CPU temperature', 'real disk capacity'],
    unavailableReasons: {}, raw: rep,
  })
}

// ── Local-agent analysis (original app) ─────────────────────────────────
const UNSUPPORTED = /معجون|مراوح|سيليكون|استهلاك 90%|thermal paste|fans \(|silicon|90% life/i
export function normalizeAnalysis(rep, scannedAt) {
  const card = (k) => (rep.cards || []).find((c) => c.key === k)
  const ev = Object.fromEntries((rep.evidence || []).map((e) => [e.k, e]))
  const wear = parseFloat(ev['استهلاك التخزين (Wear)']?.v)
  const temp = parseFloat(ev['حرارة الجهاز (Thermal Zone)']?.v)
  const batHealth = num(card('battery')?.health_percent)
  const ramGb = parseFloat(card('ram')?.value)
  const cpuModel = cleanValue(card('cpu')?.value)
  const coresN = parseInt((card('cpu')?.note || '').match(/(\d+)\s*(?:Thread|نواة\/Thread)/)?.[1] || (card('cpu')?.note || '').match(/(\d+)\s*نواة/)?.[1])
  const gpuName = cleanValue(card('gpu')?.value)
  const vram = parseFloat((ev['كارت الشاشة']?.v || '').match(/VRAM ([\d.]+) GB/)?.[1])
  const ramType = (ev['الرامات']?.v || '').match(/(DDR\d|LPDDR\d\w*)/)?.[1] || null
  const ramSpeed = parseFloat((ev['الرامات']?.v || '').match(/@ ([\d.]+) MT/)?.[1])
  const cycles = parseInt((card('battery')?.note || '').match(/(\d+) دورة/)?.[1])
  const freePct = parseFloat((card('ssd')?.note || '').match(/فاضي ([\d.]+)%/)?.[1])
  const storageScore = wearScore(Number.isFinite(wear) ? wear : null)
  const components = {
    cpu: comp('cpu', cpuModel || (Number.isFinite(coresN) ? `${coresN} cores` : null), tempScore(Number.isFinite(temp) ? temp : null),
      cpuModel || Number.isFinite(coresN) ? 'measured' : 'unavailable',
      Number.isFinite(temp) ? `measured temperature ${temp}°C (operating condition)` : 'CPU identity measured; temperature unavailable',
      Number.isFinite(temp) ? `حرارة مقاسة ${temp}°` : 'المعالج معروف؛ الحرارة غير متاحة فلا درجة',
      { model: cpuModel, coresLogical: Number.isFinite(coresN) ? coresN : null, tempC: Number.isFinite(temp) ? temp : null }),
    ram: comp('ram', card('ram')?.value || null, ramScore(Number.isFinite(ramGb) ? ramGb : null),
      Number.isFinite(ramGb) ? 'measured' : 'unavailable', 'measured RAM capacity — capacity/performance indicator, not RAM hardware health', 'سعة رامات مقاسة — مؤشر سعة/أداء، ليست صحة رامات',
      { gb: Number.isFinite(ramGb) ? ramGb : null, ramType, ramSpeed: Number.isFinite(ramSpeed) ? ramSpeed : null, ramModules: null }),
    storage: comp('storage', card('ssd')?.value || null,
      storageScore,
      storageScore != null ? 'measured' : 'unavailable',
      Number.isFinite(wear) ? `measured disk wear ${wear}%` : 'disk wear unavailable — free space is capacity only, not disk health',
      Number.isFinite(wear) ? `استهلاك قرص مقاس ${wear}%` : 'استهلاك القرص غير متاح — المساحة الفارغة سعة فقط',
      { freePct: Number.isFinite(freePct) ? freePct : null, capacityScore: freeScore(Number.isFinite(freePct) ? freePct : null), capacityWarning: Number.isFinite(freePct) && freePct < 10, wearPercent: Number.isFinite(wear) ? wear : null, smartOk: null, disk: { type: (card('ssd')?.value || '').toLowerCase() || null, name: (ev['نوع التخزين']?.v || '').split('—')[1]?.trim() || null } }),
    battery: comp('battery', batHealth != null ? `${batHealth}% health` : null, batteryScore(batHealth),
      batHealth != null ? 'measured' : 'unavailable',
      batHealth != null ? `measured battery health ${batHealth}%` : 'battery health unavailable',
      batHealth != null ? `صحة بطارية مقاسة ${batHealth}%` : 'صحة البطارية غير متاحة',
      { healthPercent: batHealth, chargePercent: null, cycles: Number.isFinite(cycles) ? cycles : null }),
    gpu: comp('gpu', gpuName, null,
      gpuName ? 'measured' : 'unavailable',
      gpuName ? 'GPU identity measured' : 'GPU unavailable from browser/agent — no GPU name was reported', gpuName ? 'كارت الشاشة معروف' : 'غير متاح من المتصفح — لم يُبلَّغ عن اسم كارت شاشة', { gpus: gpuName ? [{ name: gpuName, vram_gb: Number.isFinite(vram) ? vram : null }] : [] }),
  }
  if (components.cpu.tempC == null) { components.cpu.score = null; components.cpu.status = 'unavailable' }
  const out = finish({
    kind: 'local-agent', scannedAt, device: { os: null, model: strOrNull(rep.device) },
    components,
    fields: (rep.evidence || []).map((e) => ({
      key: strOrNull(e.k) || 'field', value: primitiveValue(e.v), kind: e.real ? 'measured' : 'estimated', note: strOrNull(e.src) || undefined,
    })),
    unavailable: [], unavailableReasons: {}, raw: rep,
  })
  // Keep backend risks/actions only when they are not unsupported lifespan
  // predictions (also protects reports saved before this fix).
  out.legacyRisks = (rep.risks || []).filter((r) => !UNSUPPORTED.test(`${r.name} ${r.why}`))
  out.legacyActions = (rep.actions || []).filter((a) => !UNSUPPORTED.test(`${a.title} ${a.detail}`))
  out.measuredPct = num(rep.measured_pct) ?? out.measuredPct
  return out
}

export function normalizeScan(payload, kind, scannedAt) {
  if (!payload || typeof payload !== 'object') return null
  if (payload.schema === SCAN_SCHEMA) {
    // Re-derive categories/health so reports saved under the old
    // methodology never keep a misleading Overall Health score.
    const components = { ...payload.components }
    for (const [key, c] of Object.entries(components)) {
      if (!c) continue
      const cleaned = cleanValue(c.value)
      const value = cleaned || (key === 'cpu' && c.coresLogical ? `${c.coresLogical} cores` : null)
      components[key] = { ...c, value, category: CATEGORY[key] || c.category || 'capacity',
        countsTowardHealth: CATEGORY[key] === 'health' }
    }
    const st = components.storage
    if (st) {
      st.score = st.smartOk === false ? 10 : wearScore(num(st.wearPercent))
      st.status = statusOf(st.score)
      st.kind = st.score != null ? 'measured' : 'unavailable'
      st.capacityScore = freeScore(num(st.freePct))
      st.capacityWarning = st.freePct != null && st.freePct < 10
    }
    const health = computeHealth(components)
    const fields = (Array.isArray(payload.fields) ? payload.fields : []).map((f) => ({
      key: strOrNull(f?.key) || 'field', value: primitiveValue(f?.value),
      kind: ['measured', 'estimated', 'unavailable'].includes(f?.kind) ? f.kind : 'unavailable',
      note: strOrNull(f?.note) || undefined }))
    const bilingual = (list) => (Array.isArray(list) ? list : [])
      .map((i) => ({ sev: strOrNull(i?.sev) || 'info', en: strOrNull(i?.en) || '', ar: strOrNull(i?.ar) || '' }))
      .filter((i) => i.en || i.ar)
    return { ...payload, components, health, score: health.score, status: health.status,
      fields, insights: bilingual(payload.insights), recommendations: bilingual(payload.recommendations),
      confidence: ['low', 'medium', 'high'].includes(payload.confidence) ? payload.confidence : 'low',
      measuredPct: num(payload.measuredPct),
      device: { os: strOrNull(payload.device?.os), osRelease: strOrNull(payload.device?.osRelease),
        arch: strOrNull(payload.device?.arch), model: strOrNull(payload.device?.model) },
      unavailable: (Array.isArray(payload.unavailable) ? payload.unavailable : []).filter((u) => typeof u === 'string') }
  }
  if (kind === 'full-scanner' || payload.scanner === 'laptop-longevity-full-scanner') {
    return normalizeFullScanner(payload, scannedAt)
  }
  if (kind === 'browser' || payload.mode === 'browser') return normalizeBrowserScan(payload, scannedAt)
  return normalizeAnalysis(payload, scannedAt)
}

// Latest saved scan, normalized — the single source every page reads.
export async function latestScan(store = reportStore()) {
  const record = await store.latest()
  if (!record) return null
  return { record, scan: normalizeScan(record.payload, record.kind, record.createdAt) }
}

export async function saveScan(kind, payload, store = reportStore()) {
  const scan = normalizeScan(payload, kind, Date.now())
  const record = await store.save(kind, scan)
  return { record, scan }
}

// Pages share this: latest saved scan first (public website + reopening),
// otherwise a live local-agent analysis normalized the same way (not saved
// until the user explicitly runs a scan).
export async function loadCurrentScan(fetchAnalysisFn, store = reportStore()) {
  try {
    const latest = await latestScan(store)
    if (latest?.scan) return { ...latest, source: 'saved' }
  } catch { /* IndexedDB unavailable */ }
  if (fetchAnalysisFn) {
    const analysis = await fetchAnalysisFn()
    return { record: null, scan: normalizeScan(analysis, 'local-agent', Date.now()), source: 'live-agent' }
  }
  return { record: null, scan: null, source: 'none' }
}

// Every hardware field, shown everywhere: value when measured, otherwise
// unavailable + reason + how to get it. Never blank, never غير معروف alone.
export function hardwareRows(scan) {
  if (!scan) return []
  const c = scan.components || {}; const raw = scan.raw || {}; const d = scan.device || {}
  const browser = scan.kind === 'browser'
  const how = browser
    ? { en: 'Download & run the Full Scanner below to read it', ar: 'نزّل وشغّل الفاحص الكامل تحت عشان يقرأها' }
    : { en: 'Run the Full Scanner on this device to read it', ar: 'شغّل الفاحص الكامل على الجهاز ده عشان يقرأها' }
  const row = (en, ar, rawValue, kind, reasonEn, reasonAr) => { const value = primitiveValue(rawValue); return ({
    label: { en, ar }, value,
    kind: value != null ? (kind || 'measured') : 'unavailable',
    reason: value != null ? null : { en: reasonEn, ar: reasonAr }, how: value != null ? null : how,
  }) }
  const gpu = c.gpu?.gpus?.[0] || {}
  const disk = c.storage?.disk || raw.disk || {}
  return [
    row('Operating system', 'نظام التشغيل', [strOrNull(d.os), strOrNull(d.osRelease)].filter(Boolean).join(' ') || strOrNull(raw.os) || null, 'measured', 'OS not reported', 'النظام لم يُبلَّغ'),
    row('Device model', 'موديل الجهاز', strOrNull(d.model) || strOrNull(raw.model) || null, 'measured', 'Device model not reported by this scan', 'موديل الجهاز لم يظهر في الفحص ده'),
    row('CPU model', 'موديل المعالج', c.cpu?.model || (browser ? null : cleanValue(c.cpu?.value)), 'measured',
      browser ? 'Browsers cannot read the CPU model name' : 'CPU model not reported by this scan',
      browser ? 'المتصفح لا يستطيع قراءة اسم موديل المعالج' : 'موديل المعالج لم يظهر في الفحص ده'),
    row('CPU cores', 'أنوية المعالج', c.cpu?.coresLogical ? `${c.cpu.coresPhysical ? c.cpu.coresPhysical + ' physical / ' : ''}${c.cpu.coresLogical} logical` : null, 'measured', 'Core count not reported', 'عدد الأنوية لم يُبلَّغ'),
    row('CPU temperature', 'حرارة المعالج', c.cpu?.tempC != null ? `${c.cpu.tempC}°C` : null, 'measured',
      browser ? 'Browsers cannot read CPU temperature' : 'No temperature sensor reading in this scan',
      browser ? 'المتصفح لا يستطيع قراءة حرارة المعالج' : 'لا توجد قراءة مستشعر حرارة في الفحص ده'),
    row('RAM total', 'إجمالي الرامات', c.ram?.gb != null ? `${c.ram.kind === 'estimated' ? '~' : ''}${c.ram.gb} GB` : null, c.ram?.kind, 'RAM size not reported', 'حجم الرامات لم يُبلَّغ'),
    row('RAM type / speed / modules', 'نوع/سرعة/قطع الرامات',
      [c.ram?.ramType, c.ram?.ramSpeed ? `${c.ram.ramSpeed} MT/s` : null,
       Array.isArray(c.ram?.ramModules) && c.ram.ramModules.length ? `${c.ram.ramModules.length} modules` : c.ram?.ramModules].filter(Boolean).join(' · ') || null,
      'measured', browser ? 'Browsers cannot read RAM type/speed/modules' : 'RAM type/speed not reported (may need admin/tools)',
      browser ? 'المتصفح لا يستطيع قراءة نوع/سرعة/قطع الرامات' : 'نوع/سرعة الرامات لم تُبلَّغ (قد تحتاج صلاحيات/أدوات)'),
    row('GPU', 'كارت الشاشة', gpu.name || cleanValue(c.gpu?.value), 'measured',
      browser ? 'Browser did not expose a GPU name' : 'GPU name not reported',
      browser ? 'غير متاح من المتصفح — المتصفح لم يُظهر اسم كارت الشاشة' : 'اسم كارت الشاشة لم يُبلَّغ'),
    row('GPU VRAM', 'ذاكرة كارت الشاشة VRAM', gpu.vram_gb != null ? `${gpu.vram_gb} GB` : null, 'measured',
      'VRAM size not reported by this scan', 'حجم VRAM لم يظهر في الفحص ده'),
    row('Storage model / type', 'موديل/نوع التخزين', [disk.name, disk.type?.toUpperCase()].filter(Boolean).join(' · ') || cleanValue(c.storage?.value), 'measured',
      browser ? 'Browsers cannot read the real disk model/type' : 'Disk model/type not reported',
      browser ? 'المتصفح لا يستطيع قراءة موديل/نوع القرص الحقيقي' : 'موديل/نوع القرص لم يُبلَّغ'),
    row('Storage size / free', 'حجم التخزين / الفاضي',
      c.storage?.totalGb ? `${c.storage.freeGb ?? '—'} / ${c.storage.totalGb} GB free` : c.storage?.freePct != null ? `${c.storage.freePct}% free` : null,
      'measured', browser ? 'Browser quota is not real disk size' : 'Disk size/free not reported',
      browser ? 'حصة المتصفح ليست حجم القرص الحقيقي' : 'حجم/مساحة القرص لم تُبلَّغ'),
    row('Disk SMART / wear', 'SMART / استهلاك القرص',
      c.storage?.wearPercent != null ? `Wear ${c.storage.wearPercent}%` : c.storage?.smartOk != null ? (c.storage.smartOk ? 'SMART OK' : 'SMART failure predicted') : null,
      'measured', browser ? 'Browsers cannot read SMART/wear' : 'SMART/wear needs smartmontools or admin on this system',
      browser ? 'المتصفح لا يستطيع قراءة SMART/الاستهلاك' : 'SMART/الاستهلاك يحتاج smartmontools أو صلاحيات مسؤول'),
    row('Battery health', 'صحة البطارية', c.battery?.healthPercent != null ? `${c.battery.healthPercent}%` : null, 'measured',
      browser ? 'Browsers cannot read battery health' : 'Battery health not reported (desktop or no readable battery)',
      browser ? 'المتصفح لا يستطيع قراءة صحة البطارية' : 'صحة البطارية لم تُبلَّغ (جهاز مكتبي أو بطارية غير مقروءة)'),
    row('Battery charge', 'شحن البطارية', c.battery?.chargePercent != null ? `${c.battery.chargePercent}%${c.battery.statusText ? ' · ' + c.battery.statusText : ''}` : null, c.battery?.kind === 'estimated' ? 'estimated' : 'measured',
      'Battery charge not reported', 'شحن البطارية لم يُبلَّغ'),
    row('Battery cycles', 'دورات شحن البطارية', c.battery?.cycles != null ? String(c.battery.cycles) : null, 'measured',
      browser ? 'Browsers cannot read battery cycles' : 'Cycle count not reported by this battery/system',
      browser ? 'المتصفح لا يستطيع قراءة دورات البطارية' : 'عدد الدورات لم يُبلَّغ من البطارية/النظام'),
  ]
}
