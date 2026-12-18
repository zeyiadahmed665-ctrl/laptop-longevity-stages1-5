import { useLang } from '../i18n.jsx'
import { LayoutDashboard, ScanSearch, FileHeart, Bot, Settings, Info, Laptop } from 'lucide-react'

// Sidebar navigation with consistent Lucide icons.
const mainItems = [
  { id: 'dashboard', label: 'Dashboard', Icon: LayoutDashboard },
  { id: 'scan', label: 'Full Scan', Icon: ScanSearch },
  { id: 'report', label: 'Health Report', Icon: FileHeart },
  { id: 'byte', label: 'Byte Assistant', Icon: Bot },
]

const bottomItems = [
  { id: 'settings', label: 'Settings', Icon: Settings },
  { id: 'about', label: 'About', Icon: Info },
]

function NavButton({ item, active, onSelect }) {
  const { Icon } = item
  const { t } = useLang()
  return (
    <button
      onClick={() => onSelect(item.id)}
      className={
        'flex w-full items-center gap-3 rounded-lg px-3.5 py-2.5 text-left text-[14.5px] transition-colors ' +
        (active
          ? 'bg-blue-600 font-medium text-white'
          : 'text-slate-400 hover:bg-white/5 hover:text-slate-100')
      }
    >
      <Icon size={19} strokeWidth={1.9} />
      <span className="max-md:hidden">{t(item.label)}</span>
    </button>
  )
}

export default function Sidebar({ page, onSelect }) {
  const { lang, setLang } = useLang()
  return (
    <aside className="card flex w-56 shrink-0 flex-col p-4 max-md:w-[72px] max-md:items-center">
      <div className="mb-9 flex items-center gap-3 px-1.5 max-md:justify-center">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-600/15 text-sky-400">
          <Laptop size={22} strokeWidth={1.9} />
        </div>
        <div className="text-[15px] font-semibold leading-tight max-md:hidden">
          Laptop
          <br />
          Longevity
        </div>
      </div>

      <nav className="flex flex-col gap-1">
        {mainItems.map((item) => (
          <NavButton key={item.id} item={item} active={page === item.id} onSelect={onSelect} />
        ))}
      </nav>

      <div className="mt-auto flex gap-1 border-t border-[#1b2f4d] pt-3 max-md:flex-col">
        {['en', 'ar'].map((l) => (
          <button key={l} onClick={() => setLang(l)}
            className={'flex-1 rounded-lg px-2 py-1.5 text-[13px] font-semibold transition-colors ' +
              (lang === l ? 'bg-blue-600 text-white' : 'text-slate-400 hover:bg-white/5')}>
            {l === 'en' ? 'EN' : 'AR'}
          </button>
        ))}
      </div>
      <nav className="mt-2 flex flex-col gap-1">
        {bottomItems.map((item) => (
          <NavButton key={item.id} item={item} active={page === item.id} onSelect={onSelect} />
        ))}
      </nav>
    </aside>
  )
}
