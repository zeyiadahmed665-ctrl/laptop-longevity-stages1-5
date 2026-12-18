import { useEffect, useState } from 'react'
import { useLang } from '../i18n.jsx'
import { Send, Loader2, Copy, Check, Plus, Trash2, MessageSquare } from 'lucide-react'
import { askByte } from '../api.js'

// Byte AI Assistant chat with official avatar, formatted messages,
// copy button, and contextual quick options that send real questions.
const AVATAR = '/assets/byte-avatar.png'

// Dynamic quick options: based on the user's actual question first,
// then Byte's reply, so options change as the conversation progresses.
function suggestionsFor(reply, question = '') {
  const q = question.toLowerCase()
  const t = (reply || '').toLowerCase()
  const has = (re) => re.test(q) || re.test(t)
  if (/buy|purchase|اشتري|شراء/.test(q) && /ram|memory|رام/.test(q)) {
    return [
      'What is my laptop model and its maximum RAM capacity?',
      'Which RAM generation and frequency does my laptop support?',
      'I want 16 GB total. Is that compatible with my laptop?',
      'What should I check before buying a RAM module?',
    ]
  }
  if (/ram|memory|رام/.test(q)) {
    return [
      'How much RAM do I have now, based on my scan?',
      'What is the maximum RAM my laptop supports?',
      'DDR4 or DDR5: how do I verify before buying?',
    ]
  }
  if (/battery|بطارية/.test(q)) {
    return [
      'Explain my battery health from the scan results.',
      'Should I replace my battery now?',
      'How do I slow down battery wear?',
    ]
  }
  if (/heat|overheat|temperature|حرارة|سخون/.test(q)) {
    return [
      'What causes my laptop to overheat?',
      'How do I clean the fans safely?',
      'When should thermal paste be replaced?',
    ]
  }
  if (/ssd|storage|تخزين|هارد/.test(q)) {
    return [
      'Is my storage healthy based on the scan?',
      'What SSD type is compatible with my laptop?',
      'How much free space should I keep?',
    ]
  }
  if (/slow|speed|بطيء|سرعة/.test(q)) {
    return [
      'Why is my laptop slow, based on my scan?',
      'Which upgrade gives the biggest speed improvement?',
      'Give me a complete optimization plan.',
    ]
  }
  if (/where|location|directions|map|فين|مكان|اتجاهات|خريطة/.test(q)) {
    return [
      'Explain my latest scan results instead.',
      'How can I improve my laptop speed?',
    ]
  }
  if (has(/health|score|صحة/)) {
    return [
      'Explain my overall health score.',
      'What is my most critical component?',
      'Give me a complete optimization plan.',
    ]
  }
  return [
    'Explain my latest scan results.',
    'How can I improve my laptop speed?',
    'Can I upgrade my RAM?',
  ]
}

// Minimal, safe formatting: headings, bullets, numbered steps, bold.
// Text is rendered as React nodes, never as raw HTML.
function renderInline(text) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**')
      ? <b key={i} className="text-white">{part.slice(2, -2)}</b>
      : part,
  )
}

function FormattedText({ text }) {
  const lines = text.split('\n')
  const blocks = []
  let list = null
  const flush = () => { if (list) { blocks.push(list); list = null } }
  lines.forEach((raw, i) => {
    const line = raw.trim()
    if (!line) { flush(); return }
    const callout = line.match(/^(✅|⚠️|🔴|ℹ️)\s*(.*)/)
    if (callout) {
      flush()
      const color = callout[1] === '✅' ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100'
        : callout[1] === '🔴' ? 'border-red-500/40 bg-red-500/10 text-red-100'
        : callout[1] === '⚠️' ? 'border-orange-500/40 bg-orange-500/10 text-orange-100'
        : 'border-sky-500/40 bg-sky-500/10 text-sky-100'
      blocks.push(<div key={i} className={`mt-2 rounded-xl border px-3.5 py-2.5 ${color}`}>{callout[1]} {renderInline(callout[2])}</div>)
      return
    }
    if (line.startsWith('|') && line.endsWith('|')) {
      const cells = line.slice(1, -1).split('|').map((c) => c.trim())
      if (cells.every((c) => /^[-: ]+$/.test(c))) return
      if (!list || list.kind !== 'table') { flush(); list = { kind: 'table', items: [] } }
      list.items.push(cells)
      return
    }
    const heading = line.match(/^#{1,3}\s+(.*)/)
    const bullet = line.match(/^[-•*]\s+(.*)/)
    const numbered = line.match(/^\d+[.)]\s+(.*)/)
    if (heading) {
      flush()
      blocks.push(<h3 key={i} className="mt-3 text-[15px] font-semibold text-sky-200 first:mt-0">{renderInline(heading[1])}</h3>)
    } else if (bullet || numbered) {
      const type = bullet ? 'ul' : 'ol'
      if (!list || list.kind !== type) { flush(); list = { kind: type, items: [] } }
      list.items.push(<li key={i}>{renderInline((bullet || numbered)[1])}</li>)
    } else {
      flush()
      blocks.push(<p key={i} className="mt-2 first:mt-0">{renderInline(line)}</p>)
    }
  })
  flush()
  return (
    <div dir="auto">
      {blocks.map((b, i) =>
        b && b.kind
          ? (b.kind === 'table'
              ? <div key={i} className="mt-2 overflow-x-auto"><table className="w-full border-collapse text-[13.5px]"><tbody>{b.items.map((row, r) => <tr key={r} className={r === 0 ? 'font-semibold text-sky-200' : ''}>{row.map((c, ci) => <td key={ci} className="border border-[#2a4a75] px-2.5 py-1.5">{renderInline(c)}</td>)}</tr>)}</tbody></table></div>
              : b.kind === 'ul'
              ? <ul key={i} className="mt-2 list-disc space-y-1 ps-5">{b.items}</ul>
              : <ol key={i} className="mt-2 list-decimal space-y-1 ps-5">{b.items}</ol>)
          : b,
      )}
    </div>
  )
}

const GREETING = { from: 'byte', text: "Hello! I'm Byte, your laptop assistant. Ask me about hardware, upgrades, maintenance, buying guidance, or your scan results." }

function newConversation(messages = [GREETING]) {
  return { id: Date.now().toString(36) + Math.random().toString(36).slice(2, 7),
           title: 'New Chat', createdAt: Date.now(), messages }
}

function loadConversations() {
  try {
    const saved = JSON.parse(localStorage.getItem('byte-conversations') || 'null')
    if (Array.isArray(saved) && saved.length) return saved
  } catch { /* migrate below */ }
  try {
    const old = JSON.parse(sessionStorage.getItem('byte-chat') || 'null')
    if (Array.isArray(old) && old.length) {
      const first = old.find((m) => m.from === 'user')
      const conv = newConversation(old)
      if (first) conv.title = first.text.slice(0, 42)
      return [conv]
    }
  } catch { /* fresh */ }
  return [newConversation()]
}

export default function ByteAssistant() {
  const { t, lang } = useLang()
  const [conversations, setConversations] = useState(loadConversations)
  const [activeId, setActiveId] = useState(null)
  useEffect(() => {
    if (!activeId && conversations.length) setActiveId(conversations[0].id)
  }, [activeId, conversations])
  const active = conversations.find((c) => c.id === activeId) || conversations[0]
  const messages = active?.messages || [GREETING]

  useEffect(() => {
    try { localStorage.setItem('byte-conversations', JSON.stringify(conversations)) } catch { /* ignore */ }
  }, [conversations])

  function setMessages(updater) {
    setConversations((all) => all.map((c) => {
      if (c.id !== active.id) return c
      const next = typeof updater === 'function' ? updater(c.messages) : updater
      const first = next.find((m) => m.from === 'user')
      return { ...c, messages: next, title: first ? first.text.slice(0, 42) : c.title }
    }))
  }

  function startNewChat() {
    const conv = newConversation()
    setConversations((all) => [conv, ...all])
    setActiveId(conv.id)
    setOptions(suggestionsFor(''))
  }

  function deleteConversation(id) {
    if (!window.confirm(t('Delete this conversation permanently?'))) return
    setConversations((all) => {
      const rest = all.filter((c) => c.id !== id)
      if (!rest.length) {
        const conv = newConversation()
        setActiveId(conv.id)
        return [conv]
      }
      if (id === activeId) setActiveId(rest[0].id)
      return rest
    })
  }

  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [copied, setCopied] = useState(null)
  const [options, setOptions] = useState(() => suggestionsFor(''))
  // Privacy: unchecked by default for every visit to this page. The latest
  // local scan is read and attached only while the user leaves this on.
  const [includeLatestScan, setIncludeLatestScan] = useState(false)

  async function send(textArg) {
    const text = (textArg ?? input).trim()
    if (!text || sending) return
    const history = messages.map((m) => ({ from: m.from, text: m.text }))
    const includeScanForThisMessage = includeLatestScan
    // Consent is per message: reset immediately so the next message is
    // local-report-free unless the user explicitly turns it on again.
    setIncludeLatestScan(false)
    setMessages((m) => [...m, { from: 'user', text }])
    setInput('')
    setSending(true)
    try {
      const reply = await askByte(text, history, {
        includeLatestScan: includeScanForThisMessage,
      })
      setMessages((m) => [...m, { from: 'byte', text: reply }])
      setOptions(suggestionsFor(reply, text))
    } catch (err) {
      setMessages((m) => [...m, { from: 'byte', text: err.message, error: true }])
      setOptions(suggestionsFor('', text))
    }
    setSending(false)
  }

  async function copyMessage(index, text) {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(index)
      setTimeout(() => setCopied(null), 1600)
    } catch { /* clipboard unavailable */ }
  }

  const panel = (
    <aside className="card h-fit p-5 lg:sticky lg:top-6">
      <h2 className="text-[15px] font-semibold text-sky-200">{t('Explore More')}</h2>
      <p className="mt-1 text-[12.5px] text-slate-500">{t('Suggested questions based on this conversation')}</p>
      <div className="mt-4 flex flex-col gap-2 max-lg:flex-row max-lg:flex-wrap">
        {options.map((q) => (
          <button
            key={q}
            onClick={() => send(q)}
            disabled={sending}
            className="rounded-xl border border-sky-500/25 bg-sky-500/[0.07] px-3.5 py-2.5 text-left text-[13.5px] text-sky-100 transition-colors hover:bg-sky-500/15 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-sky-400"
          >
            {t(q)}
          </button>
        ))}
      </div>
    </aside>
  )

  return (
    <div className="grid gap-6 lg:grid-cols-[240px_1fr_280px]">
    <aside className="card h-fit p-4 lg:sticky lg:top-6">
      <button onClick={startNewChat}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-[14px] font-semibold text-white transition-colors hover:bg-blue-500 focus:outline-none focus:ring-2 focus:ring-sky-400">
        <Plus size={17} /> {t('New Chat')}
      </button>
      <div className="mt-4 flex max-h-[55vh] flex-col gap-1 overflow-y-auto max-lg:max-h-40">
        {conversations.map((c) => (
          <div key={c.id} className={'group flex items-center gap-2 rounded-lg px-2.5 py-2 ' + (c.id === active.id ? 'bg-blue-600/20' : 'hover:bg-white/5')}>
            <MessageSquare size={15} className="shrink-0 text-sky-400" />
            <button onClick={() => setActiveId(c.id)} className="min-w-0 flex-1 truncate text-left text-[13.5px] text-slate-200" title={c.title}>
              {c.title === 'New Chat' ? t('New Chat') : c.title}
            </button>
            <button onClick={() => deleteConversation(c.id)} aria-label={t('Delete conversation')}
              className="shrink-0 text-slate-500 transition-colors hover:text-red-400 focus:outline-none focus:ring-2 focus:ring-red-400 rounded">
              <Trash2 size={15} />
            </button>
          </div>
        ))}
      </div>
    </aside>
    <div className="flex min-h-[calc(100vh-6rem)] flex-col">
      <div className="flex items-center gap-4">
        <img src={AVATAR} alt="Byte" className="h-16 w-16 rounded-2xl border border-sky-500/30 object-cover" />
        <div>
          <h1 className="text-[26px] font-semibold tracking-tight">Byte</h1>
          <p className="text-[15px] text-slate-400">{t('Your smart laptop companion')}</p>
        </div>
      </div>

      <div className="mt-7 flex flex-1 flex-col gap-4 overflow-y-auto">
        {messages.map((m, i) => (
          <div key={i} className={'fade-in flex gap-3 ' + (m.from === 'user' ? 'flex-row-reverse' : '')}>
            {m.from === 'byte' && (
              <img src={AVATAR} alt="Byte" className="h-9 w-9 shrink-0 rounded-full border border-sky-500/30 object-cover" />
            )}
            <div
              className={
                'max-w-[75%] rounded-2xl px-4 py-3 text-[14.5px] leading-relaxed ' +
                (m.from === 'user'
                  ? 'bg-blue-600 text-white'
                  : m.error
                    ? 'border border-orange-500/40 bg-orange-500/10 text-orange-100'
                    : 'card text-slate-100')
              }
            >
              {m.from === 'byte' ? <FormattedText text={m.text} /> : <span dir="auto">{m.text}</span>}
              {m.from === 'byte' && !m.error && (
                <button
                  onClick={() => copyMessage(i, m.text)}
                  className="mt-2 flex items-center gap-1.5 text-[12px] text-slate-400 transition-colors hover:text-sky-300 focus:outline-none focus:ring-2 focus:ring-sky-400 rounded"
                >
                  {copied === i ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
                  {copied === i ? t('Copied!') : t('Copy')}
                </button>
              )}
            </div>
          </div>
        ))}
        {sending && (
          <div className="card flex items-center gap-2 self-start px-4 py-3 text-[14px] text-slate-400">
            <Loader2 size={16} className="animate-spin" /> Byte is thinking…
          </div>
        )}
      </div>

      <label className="card mt-4 flex cursor-pointer items-start gap-3 px-4 py-3 text-[13.5px] leading-relaxed text-slate-300">
        <input
          type="checkbox"
          checked={includeLatestScan}
          disabled={sending}
          onChange={(e) => setIncludeLatestScan(e.target.checked)}
          className="mt-0.5 h-4 w-4 shrink-0 accent-blue-600"
        />
        <span>
          <span className="font-semibold text-slate-100">
            {lang === 'ar'
              ? 'إرفاق أحدث تقرير فحص مع هذه الرسالة'
              : 'Include my latest scan with this message'}
          </span>
          <span className="mt-0.5 block text-slate-400">
            {t('Off by default: Byte receives only your message and conversation history. If you turn this on, the required technical fields from your latest locally saved scan are sent to the project server and Google Gemini so Byte can explain them. Personal identifiers are not included. It turns itself off after each message, and turning it off keeps future messages local-report-free.')}
          </span>
        </span>
      </label>

      <div className="mt-3 flex gap-3">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && send()}
          placeholder={t('Ask about your laptop…')}
          className="card flex-1 px-4 py-3 text-[15px] text-white placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-400"
        />
        <button
          onClick={() => send()}
          disabled={sending || !input.trim()}
          aria-label="Send"
          className="flex items-center justify-center rounded-lg bg-blue-600 px-5 text-white transition-colors hover:bg-blue-500 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-sky-400"
        >
          {sending ? <Loader2 size={19} className="animate-spin" /> : <Send size={19} />}
        </button>
      </div>
    </div>
    <div>{panel}</div>
    </div>
  )
}
