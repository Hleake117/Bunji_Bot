import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, fmt, type PracticeHistory, type PracticeResult, type PracticeSession } from '../api'
import { PriceChart, type Level, type Mark } from '../components/PriceChart'

const SPEEDS: [number, string][] = [[1500, '1×'], [700, '2×'], [300, '5×'], [100, '15×']]
const closeTime = (t: number) => new Date((t + 300) * 1000).toLocaleTimeString('en-US',
  { timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit' })
const sign = (n: number | null | undefined) => (n == null ? '' : n > 0 ? 'pos' : n < 0 ? 'neg' : '')

export function Practice() {
  const [symbol, setSymbol] = useState('')
  const [days, setDays] = useState<string[]>([])
  const [day, setDay] = useState('')
  const [sess, setSess] = useState<PracticeSession | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [cursor, setCursor] = useState(0)          // number of completed bars shown
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(700)
  const [trades, setTrades] = useState<PracticeResult[]>([])
  const [hist, setHist] = useState<PracticeHistory | null>(null)
  const pausedForSignal = useRef(false)

  const loadHist = useCallback(() => api.practiceHistory().then(setHist).catch(() => {}), [])
  useEffect(() => { loadHist() }, [loadHist])

  const start = useCallback(async (sym: string, d: string) => {
    setLoading(true); setErr(null); setPlaying(false)
    try {
      const s = await api.practiceSession(sym, d)
      setSess(s); setTrades([]); pausedForSignal.current = false
      setCursor(s.or_bars)                        // start with the opening range on screen
    } catch (e) { setErr((e as Error).message) } finally { setLoading(false) }
  }, [])

  const pickSymbol = async (s: string) => {
    const sym = s.trim().toUpperCase()
    if (!sym) return
    setSymbol(sym); setErr(null)
    try {
      const r = await api.practiceDays(sym)
      setDays(r.days); setDay(r.days[0] ?? '')
      if (!r.days.length) setErr(`No past sessions for ${sym}`)
    } catch (e) { setErr((e as Error).message) }
  }
  const random = async () => {
    setErr(null)
    try {
      const r = await api.practiceRandom()
      setSymbol(r.symbol)
      api.practiceDays(r.symbol).then(x => setDays(x.days)).catch(() => {})
      setDay(r.date)
      start(r.symbol, r.date)
    } catch (e) { setErr((e as Error).message) }
  }

  const total = sess?.bars.length ?? 0
  const done = !!sess && cursor >= total
  const trig = sess?.trigger
  const signalShown = !!trig && cursor > trig.bar_index

  // the replay clock
  useEffect(() => {
    if (!playing || !sess) return
    if (cursor >= total) { setPlaying(false); return }
    const id = setTimeout(() => setCursor(c => Math.min(total, c + 1)), speed)
    return () => clearTimeout(id)
  }, [playing, cursor, total, speed, sess])

  // pause when Bunji's signal fires, so you can decide
  useEffect(() => {
    if (signalShown && !pausedForSignal.current) { pausedForSignal.current = true; setPlaying(false) }
  }, [signalShown])

  const shown = useMemo(() => sess?.bars.slice(0, cursor) ?? [], [sess, cursor])
  const last = shown[shown.length - 1]
  const open = trades.find(t => t.ok && t.exit_bar != null && cursor <= t.exit_bar)
  const closed = trades.filter(t => t.ok && t.exit_bar != null && cursor > t.exit_bar)

  const levels = useMemo<Level[]>(() => {
    if (!sess) return []
    const l: Level[] = []
    if (cursor >= sess.or_bars && sess.or_high != null && sess.or_low != null) {
      l.push({ price: sess.or_high, label: 'range high', kind: 'range' }, { price: sess.or_low, label: 'range low', kind: 'range' })
    }
    if (open) {
      l.push({ price: open.entry, label: `you ${open.qty} @`, kind: 'position' },
        { price: open.stop, label: 'stop', kind: 'stop' }, { price: open.target, label: 'target', kind: 'target' })
    }
    return l
  }, [sess, cursor, open])

  const marks = useMemo<Mark[]>(() => {
    if (!sess) return []
    const m: Mark[] = []
    if (signalShown && trig) m.push({ time: sess.bars[trig.bar_index].time, kind: 'trigger', text: 'signal' })
    for (const t of trades.filter(x => x.ok)) {
      m.push({ time: sess.bars[t.entry_bar].time, kind: 'buy', text: `buy ${t.qty}` })
      if (t.exit_bar != null && cursor > t.exit_bar) {
        m.push({ time: sess.bars[t.exit_bar].time, kind: (t.r ?? 0) > 0 ? 'sell-win' : 'sell-loss', text: fmt.r(t.r) })
      }
    }
    return m
  }, [sess, signalShown, trig, trades, cursor])

  const onTraded = (r: PracticeResult) => { setTrades(ts => [...ts, r]); loadHist() }

  return (
    <section className="practice">
      <div className="card">
        <div className="toolbar">
          <h3>Practice replay</h3>
          <span className="muted small">Trade a past day candle by candle. Same rules and fills as paper trading; the future stays hidden.</span>
        </div>
        <div className="form-row">
          <label>Stock
            <input className="search" value={symbol} onChange={e => setSymbol(e.target.value.toUpperCase())}
              onBlur={e => pickSymbol(e.target.value)} onKeyDown={e => e.key === 'Enter' && pickSymbol(symbol)} placeholder="e.g. NVDA" />
          </label>
          <label>Day
            <select value={day} onChange={e => setDay(e.target.value)} disabled={!days.length}>
              {days.map(d => <option key={d} value={d}>{new Date(`${d}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })}</option>)}
            </select>
          </label>
          <button className="btn primary" disabled={!symbol || !day || loading} onClick={() => start(symbol, day)}>
            {loading ? 'Loading…' : 'Start replay'}</button>
          <button className="btn" onClick={random} disabled={loading}>Random day</button>
        </div>
        {err && <p className="error small">{err}</p>}
      </div>

      {sess && (
        <div className="sp-grid">
          <div className="stack">
            <div className="card">
              <div className="toolbar">
                <b>{sess.symbol}</b>
                <span className="muted small">{new Date(`${sess.date}T12:00:00`).toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' })}</span>
                <span className="spacer" />
                <span className="replay-clock">{last ? `${closeTime(last.time)} ET` : '9:30 AM ET'}</span>
                <span className="muted small">bar {cursor}/{total}</span>
              </div>
              <PriceChart bars={shown} levels={levels} marks={marks} fitKey={`${sess.symbol}-${sess.date}`} follow
                label="Replay of a past session's 5-minute candles" />
              <div className="replay-controls">
                <button className="btn primary" onClick={() => setPlaying(p => !p)} disabled={done}>{playing ? '❚❚ Pause' : '▶ Play'}</button>
                <button className="btn" onClick={() => setCursor(c => Math.min(total, c + 1))} disabled={done || playing}>+1 bar</button>
                <button className="btn" onClick={() => setCursor(c => Math.min(total, c + 6))} disabled={done || playing}>+30 min</button>
                <div className="seg" role="radiogroup" aria-label="Replay speed">
                  {SPEEDS.map(([ms, label]) => <button key={ms} role="radio" aria-checked={speed === ms}
                    className={speed === ms ? 'on' : ''} onClick={() => setSpeed(ms)}>{label}</button>)}
                </div>
                <span className="spacer" />
                <button className="btn" onClick={() => { setPlaying(false); setCursor(total) }} disabled={done}>Skip to close</button>
              </div>
              {signalShown && trig && sess.plan && !trades.length && !done && (
                <div className="signal-banner">
                  <b>Bunji's signal at {trig.time} ET:</b> closed {fmt.px(trig.price)}, above the range high {fmt.px(sess.or_high)}.
                  Plan: stop {fmt.px(sess.plan.stop)}, target {sess.plan.target_r}R. Take it, or pass?
                </div>
              )}
            </div>

            {closed.map(t => <ResultCard key={t.id} t={t} />)}
            {done && <DayEnd sess={sess} trades={trades} onNext={random} />}
          </div>

          <aside className="sp-aside">
            <PracticeTicket sess={sess} cursor={cursor} open={open ?? null} closedCount={closed.length}
              taken={trades.filter(t => t.ok).length} lastClose={last?.c ?? null} onTraded={onTraded} />
          </aside>
        </div>
      )}

      <PracticeStats hist={hist} onClear={async () => { await api.practiceClear(); loadHist() }} />
    </section>
  )
}

function PracticeTicket({ sess, cursor, open, taken, lastClose, onTraded }: {
  sess: PracticeSession; cursor: number; open: PracticeResult | null; closedCount: number; taken: number
  lastClose: number | null; onTraded: (r: PracticeResult) => void
}) {
  const defStop = sess.plan?.stop ?? (sess.or_high != null && sess.or_low != null ? Math.floor((sess.or_high + sess.or_low) * 50) / 100 : 0)
  const [stop, setStop] = useState(defStop ? defStop.toFixed(2) : '')
  const [rr, setRr] = useState(String(sess.rules.target_r ?? 2))
  const [pv, setPv] = useState<PracticeResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setStop(defStop ? defStop.toFixed(2) : '') }, [sess.symbol, sess.date, defStop])

  const barIndex = cursor - 1
  const canTrade = cursor > 0 && cursor < sess.bars.length && !open && taken < 3
  useEffect(() => {
    setPv(null); setErr(null)
    if (!canTrade || !(Number(stop) > 0) || !(Number(rr) > 0)) return
    const id = setTimeout(() => {
      api.practiceTrade({ symbol: sess.symbol, date: sess.date, bar_index: barIndex, stop: Number(stop), target_r: Number(rr), preview: true })
        .then(setPv).catch(e => setErr(e.message))
    }, 200)
    return () => clearTimeout(id)
  }, [canTrade, stop, rr, barIndex, sess.symbol, sess.date])

  const buy = async () => {
    setBusy(true); setErr(null)
    try {
      const r = await api.practiceTrade({ symbol: sess.symbol, date: sess.date, bar_index: barIndex, stop: Number(stop), target_r: Number(rr) })
      if (r.ok) onTraded(r); else setErr(r.risk.reasons.join('; '))
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  if (open && lastClose != null) {
    const unreal = open.qty * (lastClose - open.entry)
    const r = (lastClose - open.entry) / (open.entry - open.stop)
    const pct = Math.max(0, Math.min(100, (100 * (lastClose - open.stop)) / (open.target - open.stop)))
    return (
      <div className="card trade-panel">
        <div className="tp-head"><h3>Your practice trade</h3><span className="badge">REPLAY</span></div>
        <div className="position">
          <div className="pos-top">
            <div><div className="muted small">You hold</div><b>{open.qty} @ {fmt.px(open.entry)}</b></div>
            <div className="pos-pnl"><b className={sign(unreal)}>{fmt.usd(unreal)}</b><span className={sign(r)}>{fmt.r(r)}</span></div>
          </div>
          <div className="range-bar"><div className="rb-fill" style={{ width: `${pct}%` }} /><div className="rb-now" style={{ left: `${pct}%` }} /></div>
          <div className="rb-labels small"><span className="neg">Stop {fmt.px(open.stop)}</span><span className="pos">Target {fmt.px(open.target)}</span></div>
          <p className="muted small">The trade runs on its own: stop, target or out by {sess.session.flat_by}. Keep playing to see how it ends. No moving the stop.</p>
        </div>
      </div>
    )
  }

  return (
    <div className="card trade-panel">
      <div className="tp-head"><h3>Buy {sess.symbol}</h3><span className="badge">REPLAY</span></div>
      <p className="muted small">Buys at the close of the last candle on screen{lastClose != null ? ` (${fmt.px(lastClose)})` : ''}, plus spread and slippage.</p>
      <div className="bb-fields">
        <label>Stop <input type="number" step="0.01" value={stop} onChange={e => setStop(e.target.value)} /></label>
        <label>Target (R from fill) <input type="number" step="0.5" min="0.5" value={rr} onChange={e => setRr(e.target.value)} /></label>
      </div>
      {sess.plan && <button className="btn small" onClick={() => { setStop(sess.plan!.stop.toFixed(2)); setRr(String(sess.plan!.target_r)) }}>Use Bunji's plan</button>}
      {pv && (
        <dl className="bb-preview">
          <div><dt>Fill ≈</dt><dd>{fmt.px(pv.entry)}</dd></div>
          <div><dt>Shares</dt><dd>{pv.qty}</dd></div>
          <div><dt>Target</dt><dd>{fmt.px(pv.target)}</dd></div>
          <div><dt>Max loss</dt><dd className="neg">{fmt.usd(pv.max_loss)}</dd></div>
        </dl>
      )}
      {pv && !pv.risk.ok && <ul className="reasons">{pv.risk.reasons.map(r => <li key={r}>{r}</li>)}</ul>}
      {err && <p className="error small">{err}</p>}
      {taken >= 3 && <p className="muted small">That's 3 trades: your daily maximum.</p>}
      <button className="btn buy wide" onClick={buy} disabled={busy || !pv?.ok}>{busy ? 'Buying…' : pv ? `Buy ${pv.qty} at ${fmt.px(pv.entry)}` : 'Buy'}</button>
    </div>
  )
}

function ResultCard({ t }: { t: PracticeResult }) {
  const win = (t.r ?? 0) > 0
  return (
    <div className={`card result ${win ? 'win' : 'loss'}`}>
      <b className={win ? 'pos' : 'neg'}>{t.reason === 'target' ? 'Target hit' : t.reason?.startsWith('stop') ? 'Stopped out' : 'Closed at the flat-by time'}: {fmt.r(t.r)} · {fmt.usd(t.pnl)}</b>
      <div className="small muted">Bought {t.qty} at {t.entry_time} for {fmt.px(t.entry)}, sold at {t.exit_time} for {fmt.px(t.exit)} · {t.on_signal ? "on Bunji's signal" : 'your own entry'}</div>
    </div>
  )
}

function DayEnd({ sess, trades, onNext }: { sess: PracticeSession; trades: PracticeResult[]; onNext: () => void }) {
  const ok = trades.filter(t => t.ok)
  const r = ok.reduce((s, t) => s + (t.r ?? 0), 0)
  return (
    <div className="card">
      <h3>Day over</h3>
      <p>
        {ok.length ? <>You took {ok.length} trade{ok.length > 1 ? 's' : ''}: <b className={sign(r)}>{fmt.r(r)}</b>. </> : 'You passed on this day. '}
        {sess.trigger && sess.plan
          ? <>Bunji's signal came at {sess.trigger.time} ET ({fmt.px(sess.trigger.price)}).</>
          : <>Bunji had no signal this day: no close above the opening range in the entry window.</>}
      </p>
      <p className="muted small">Judge the decision, not the result: a trade that followed the plan and hit its stop was still a good trade.</p>
      <button className="btn primary" onClick={onNext}>Next random day</button>
    </div>
  )
}

function PracticeStats({ hist, onClear }: { hist: PracticeHistory | null; onClear: () => void }) {
  if (!hist || !hist.summary.trades) return null
  const s = hist.summary
  return (
    <div className="card">
      <div className="toolbar"><h3>Your practice record</h3><span className="spacer" />
        <button className="btn small danger" onClick={() => confirm('Clear all practice trades?') && onClear()}>Clear</button></div>
      <div className="tiles">
        <div className="tile"><div className="muted small">Trades</div><div className="tile-v">{s.trades}</div></div>
        <div className="tile"><div className="muted small">Win rate</div><div className="tile-v">{s.win_rate}%</div></div>
        <div className="tile"><div className="muted small">Avg R / trade</div><div className={`tile-v ${sign(s.avg_r)}`}>{fmt.r(s.avg_r)}</div></div>
        <div className="tile"><div className="muted small">Total</div><div className={`tile-v ${sign(s.total_r)}`}>{fmt.r(s.total_r)}</div></div>
        <div className="tile"><div className="muted small">On Bunji's signal</div><div className="tile-v">{fmt.r(s.by_entry.on_signal.avg_r)}</div>
          <div className="muted small">{s.by_entry.on_signal.trades} trades</div></div>
        <div className="tile"><div className="muted small">Your own entries</div><div className="tile-v">{fmt.r(s.by_entry.own.avg_r)}</div>
          <div className="muted small">{s.by_entry.own.trades} trades</div></div>
      </div>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Stock</th><th>Day</th><th>In</th><th>Out</th><th>Why</th><th className="num">R</th><th className="num">P&L</th><th>Entry</th></tr></thead>
          <tbody>
            {hist.trades.slice(0, 20).map(t => (
              <tr key={t.id}>
                <td><b>{t.symbol}</b></td><td>{t.day}</td><td>{t.entry_time} @ {fmt.px(t.entry)}</td><td>{t.exit_time} @ {fmt.px(t.exit)}</td>
                <td>{t.reason}</td><td className={`num ${sign(t.r)}`}>{fmt.r(t.r)}</td><td className={`num ${sign(t.pnl)}`}>{fmt.usd(t.pnl)}</td>
                <td className="muted small">{t.on_signal ? 'signal' : 'own'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
