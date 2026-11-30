import { useCallback, useEffect, useState } from 'react'
import { api, fmt, type Market as MarketT, type PaperState, type Signals as SignalsT, type Status } from './api'
import { AskBunji } from './components/AskBunji'
import { Detail } from './views/Detail'
import { Feed } from './views/Feed'
import { Market } from './views/Market'
import { Paper } from './views/Paper'
import { Practice } from './views/Practice'
import { Settings } from './views/Settings'
import { Signals } from './views/Signals'

type Tab = 'feed' | 'signals' | 'chart' | 'paper' | 'practice' | 'market' | 'settings'

export default function App() {
  const [tab, setTab] = useState<Tab>('feed')
  const [askOpen, setAskOpen] = useState(false)
  const [askSeed, setAskSeed] = useState<string | null>(null)
  const ask = (q: string | null) => { setAskSeed(q); setAskOpen(true) }
  const [symbol, setSymbol] = useState<string | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [signals, setSignals] = useState<SignalsT | null>(null)
  const [market, setMarket] = useState<MarketT | null>(null)
  const [marketErr, setMarketErr] = useState<string | null>(null)
  const [paper, setPaper] = useState<PaperState | null>(null)
  const [scanning, setScanning] = useState(false)
  const [offline, setOffline] = useState(false)

  const loadPaper = useCallback(() => api.paper().then(setPaper).catch(() => {}), [])
  const scan = useCallback(async () => {
    setScanning(true)
    try { setSignals(await api.scan()) } finally { setScanning(false) }
  }, [])

  useEffect(() => {
    const tick = () => {
      api.status().then(s => { setStatus(s); setOffline(false) }).catch(() => setOffline(true))
      api.signals().then(setSignals).catch(() => {})
    }
    tick()
    const id = setInterval(tick, 20_000)
    return () => clearInterval(id)
  }, [])
  // first visit: kick off a scan if there is none yet
  useEffect(() => { if (signals && !signals.as_of && !scanning) scan() }, [signals, scanning, scan])
  useEffect(() => {
    if (tab !== 'market') return
    const load = () => api.market().then(m => { setMarket(m); setMarketErr(null) }).catch(e => setMarketErr(e.message))
    load()
    const id = setInterval(load, 60_000)
    return () => clearInterval(id)
  }, [tab])
  useEffect(() => {
    loadPaper()
    const id = setInterval(loadPaper, tab === 'paper' ? 10_000 : 30_000)
    return () => clearInterval(id)
  }, [tab, loadPaper])

  const open = (s: string) => { setSymbol(s); setTab('chart') }
  const m = status?.market
  const stateLabel = m ? { pre: 'Pre-market', open: 'Market open', post: 'After hours', closed: 'Market closed' }[m.state] : '…'

  return (
    <div className="app">
      <header className="top">
        <div className="brand">Bunji <span className="badge">PAPER</span></div>
        <nav role="tablist" aria-label="Sections">
          {([['feed', 'Feed'], ['signals', 'Signals'], ['chart', symbol ?? 'Stock'], ['paper', 'Paper'], ['practice', 'Practice'], ['market', 'Market'], ['settings', 'Settings']] as [Tab, string][])
            .map(([k, label]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''}
                disabled={k === 'chart' && !symbol} onClick={() => setTab(k)}>{label}</button>
            ))}
        </nav>
        <div className="clock">
          {offline ? <span className="pill off">Backend offline</span> : <>
            <span className={`dot ${m?.state === 'open' ? 'live' : ''}`} />{stateLabel}
            {m && <span className="muted"> · {fmt.time(m.now)} ET</span>}
            {status?.session.early_close && <span className="pill late">Early close {status.session.close}</span>}
            {paper?.account.auto_enabled ? <span className="pill go">Auto ON</span> : null}
          </>}
        </div>
      </header>
      <main>
        {tab === 'feed' && <Feed onOpen={open} />}
        {tab === 'signals' && <Signals data={signals} onOpen={open} onScan={scan} scanning={scanning || !!status?.scanning} />}
        {tab === 'chart' && symbol && <Detail key={symbol} symbol={symbol} onTraded={() => { loadPaper(); }} onAsk={ask} />}
        {tab === 'paper' && <Paper state={paper} refresh={loadPaper} onOpen={open} />}
        {tab === 'practice' && <Practice />}
        {tab === 'market' && <Market data={market} err={marketErr} />}
        {tab === 'settings' && <Settings />}
      </main>
      {!askOpen && <button className="ask-fab" onClick={() => ask(null)} aria-label="Ask Bunji">Ask Bunji</button>}
      <AskBunji open={askOpen} onClose={() => setAskOpen(false)} symbol={tab === 'chart' ? symbol : null} seed={askSeed} />
      <footer className="muted small">
        Education and tooling, not financial advice. Simulated money only. Prices are free Yahoo data and can lag.
        You place every real order yourself.
      </footer>
    </div>
  )
}
