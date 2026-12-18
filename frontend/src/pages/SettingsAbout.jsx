import { useEffect, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { reportStore } from '../reportsDb.js'

// Real Settings + About pages (no placeholders).
export function Settings() {
  const { t, lang, setLang } = useLang()
  const [count, setCount] = useState(null)
  const [msg, setMsg] = useState(null)

  async function refresh() {
    try { setCount((await reportStore().list()).length) } catch { setCount(0) }
  }
  useEffect(() => { refresh() }, [])

  async function clearReports() {
    const records = await reportStore().list()
    for (const r of records) await reportStore().remove(r.id)
    setMsg(t('All locally saved reports were deleted from this device.'))
    refresh()
  }

  return (
    <div>
      <h1 className="text-[26px] font-semibold tracking-tight">{t('Settings')}</h1>
      <div className="card mt-7 space-y-5 p-6 text-[15px]">
        <div className="flex flex-wrap items-center gap-3">
          <span className="min-w-40 text-slate-400">{t('Language')}</span>
          <button onClick={() => setLang('en')}
            className={`rounded-lg px-4 py-2 font-semibold ${lang === 'en' ? 'bg-blue-600 text-white' : 'border border-slate-600 text-slate-200'}`}>English</button>
          <button onClick={() => setLang('ar')}
            className={`rounded-lg px-4 py-2 font-semibold ${lang === 'ar' ? 'bg-blue-600 text-white' : 'border border-slate-600 text-slate-200'}`}>العربية</button>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <span className="min-w-40 text-slate-400">{t('Saved reports on this device')}</span>
          <b>{count ?? '…'}</b>
          <button onClick={clearReports} disabled={!count}
            className="rounded-lg border border-red-500/50 px-4 py-2 font-semibold text-red-300 hover:bg-red-500/10 disabled:opacity-50">
            {t('Delete all local reports')}
          </button>
        </div>
        {msg && <p className="text-emerald-300">{msg}</p>}
        <p className="text-[13.5px] text-slate-400">
          {t('Reports are stored only in this browser (IndexedDB) under a random local profile id. Nothing is uploaded unless you explicitly approve it. Byte also does not read or send your latest scan unless you turn on “Include my latest scan with this message”; when on, only required technical fields go to the project server and Google Gemini, without personal identifiers.')}
        </p>
      </div>
    </div>
  )
}

export function About() {
  const { t } = useLang()
  return (
    <div>
      <h1 className="text-[26px] font-semibold tracking-tight">{t('About')}</h1>
      <div className="card mt-7 space-y-4 p-6 text-[15px] text-slate-300">
        <p><b className="text-white">Laptop Longevity</b> — {t('scan your own laptop from one public link and keep your report privately on your device.')}</p>
        <ul className="list-disc space-y-2 ps-5">
          <li>{t('Preliminary browser scan: measured / estimated / unavailable labels, never invented values.')}</li>
          <li>{t('Full Scanner: a small program you download and launch yourself for CPU, GPU, RAM, storage, battery, SMART and temperatures when your system allows.')}</li>
          <li>{t('Privacy: reports stay in your browser; upload only with your explicit consent, and the server does not store them.')}</li>
          <li>{t('Byte privacy: your latest scan is not read or sent by default. It is attached only if you enable “Include my latest scan with this message”, which sends required technical fields to the project server and Google Gemini without personal identifiers.')}</li>
          <li>{t('Offline: after the page loads, browser scan, local scanner connection, and saved reports work without internet. Byte and server insights need internet.')}</li>
          <li>{t('Byte explains your real saved report only when you explicitly attach it, and never invents measurements.')}</li>
        </ul>
      </div>
    </div>
  )
}
