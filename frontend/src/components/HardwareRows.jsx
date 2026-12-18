import { useLang } from '../i18n.jsx'
import { hardwareRows } from '../scanReport.js'

const badge = {
  measured: 'border-emerald-500/40 text-emerald-300',
  estimated: 'border-amber-500/40 text-amber-300',
  unavailable: 'border-slate-600 text-slate-400',
}

// All hardware fields: value, or unavailable + reason + how to get it.
export default function HardwareRows({ scan }) {
  const { t, lang } = useLang()
  const rows = hardwareRows(scan)
  if (!rows.length) return null
  const pick = (o) => (o ? o[lang] || o.en : '')
  return (
    <div className="card mt-5 p-6">
      <h2 className="mb-3 text-[16px] font-semibold">{t('All device hardware')}</h2>
      {scan.kind === 'browser' && (
        <p className="mb-3 text-[13.5px] text-amber-200">
          {t('Browser scan cannot read the CPU model and other deep fields — download the Full Scanner to show everything.')}
        </p>
      )}
      <ul className="grid grid-cols-2 gap-x-8 gap-y-2 max-lg:grid-cols-1">
        {rows.map((r) => (
          <li key={r.label.en} className="flex flex-wrap items-center gap-2 text-[13.5px]">
            <span className="min-w-44 text-slate-400">{pick(r.label)}</span>
            {r.value != null
              ? <b className="text-slate-100">{r.value}</b>
              : <span className="text-slate-400">{t('Unavailable')} — {pick(r.reason)}. {pick(r.how)}</span>}
            <span className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${badge[r.kind]}`}>{t(r.kind)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
