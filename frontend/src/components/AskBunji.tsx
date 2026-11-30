import { useEffect, useRef, useState } from 'react'
import { api, type ChatMsg } from '../api'

const STARTERS = [
  "What's setting up right now?",
  'How is my paper trading going? Be honest.',
  "Read today's market for me.",
  'What should I practice next?',
]

export function AskBunji({ open, onClose, symbol, seed }: {
  open: boolean; onClose: () => void; symbol: string | null
  /** A question to put in the box when the panel opens (e.g. from "Ask Bunji about NVDA"). */ seed: string | null
}) {
  const [ready, setReady] = useState<boolean | null>(null)
  const [msgs, setMsgs] = useState<ChatMsg[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)

  useEffect(() => { if (open) api.askStatus().then(s => setReady(s.ready)).catch(() => setReady(false)) }, [open])
  useEffect(() => { if (open && seed) { setText(seed); setTimeout(() => input.current?.focus(), 50) } }, [open, seed])
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [msgs])

  const send = async (q: string) => {
    const question = q.trim()
    if (!question || busy) return
    const history = msgs
    setMsgs([...history, { role: 'user', content: question }, { role: 'assistant', content: '' }])
    setText(''); setBusy(true)
    const ctl = new AbortController()
    abort.current = ctl
    try {
      await api.ask(question, history, symbol, chunk => setMsgs(m => {
        const copy = m.slice()
        copy[copy.length - 1] = { role: 'assistant', content: copy[copy.length - 1].content + chunk }
        return copy
      }), ctl.signal)
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        setMsgs(m => { const c = m.slice(); c[c.length - 1] = { role: 'assistant', content: `Couldn't answer: ${(e as Error).message}` }; return c })
      }
    } finally { setBusy(false); abort.current = null }
  }

  if (!open) return null
  return (
    <div className="ask" role="dialog" aria-label="Ask Bunji">
      <header className="ask-head">
        <b>Ask Bunji</b>
        {symbol && <span className="tag">looking at {symbol}</span>}
        <span className="spacer" />
        {msgs.length > 0 && <button className="btn small" onClick={() => { abort.current?.abort(); setMsgs([]) }}>New chat</button>}
        <button className="btn small" onClick={onClose} aria-label="Close">✕</button>
      </header>

      {ready === false ? (
        <div className="ask-body">
          <p><b>Ask Bunji needs a Claude API key on this PC.</b> It's billed per question by Anthropic (a few cents each).</p>
          <ol className="small">
            <li>Create a key at console.anthropic.com (API keys).</li>
            <li>In PowerShell on this PC run:<br />
              <code>[Environment]::SetEnvironmentVariable("ANTHROPIC_API_KEY", "your-key", "User")</code></li>
            <li>Close that PowerShell window, open a new one and run <code>.\start.ps1</code> again.</li>
          </ol>
          <p className="muted small">The key stays on this PC. Never paste it into a chat or the app.</p>
        </div>
      ) : (
        <>
          <div className="ask-body" aria-live="polite">
            {!msgs.length && (
              <div className="ask-empty">
                <p className="muted small">Bunji answers from the app's live data: your rules, the market, today's signals,
                  your paper account{symbol ? ` and ${symbol}` : ''}. It can't place orders; you do that.</p>
                <div className="chips wrap">
                  {(symbol ? [`Is ${symbol} worth trading right now?`, ...STARTERS.slice(0, 3)] : STARTERS).map(s => (
                    <button key={s} onClick={() => send(s)}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`msg ${m.role}`}>
                {m.content || (busy && i === msgs.length - 1 ? <span className="muted">Bunji is thinking…</span> : '')}
              </div>
            ))}
            <div ref={end} />
          </div>
          <form className="ask-input" onSubmit={e => { e.preventDefault(); send(text) }}>
            <textarea ref={input} rows={2} value={text} onChange={e => setText(e.target.value)} placeholder="Ask about a setup, your trades, the market…"
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(text) } }} maxLength={2000} />
            {busy
              ? <button type="button" className="btn" onClick={() => abort.current?.abort()}>Stop</button>
              : <button type="submit" className="btn primary" disabled={!text.trim()}>Send</button>}
          </form>
          <p className="muted small ask-foot">Education, not financial advice. Bunji can be wrong; check the numbers.</p>
        </>
      )}
    </div>
  )
}
