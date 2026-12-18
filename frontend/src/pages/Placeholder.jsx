import { useLang } from '../i18n.jsx'
// Temporary page for sections built in later stages.
export default function Placeholder({ title, stage }) {
  const { t } = useLang()
  return (
    <div className="card p-8 text-center">
      <h1 className="mb-2 text-2xl font-extrabold">{t(title)}</h1>
      <p className="text-slate-300">{t('This page will be built in a later stage.')}</p>
    </div>
  )
}
