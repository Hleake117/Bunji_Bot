import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, fmt, type Activity, type Bar, type ChartRange, type Odds, type Preview, type SymbolView, type Trade } from '../api'
import { PriceChart, type Level, type Mark } from '../components/PriceChart'
import { timing } from './Signals'

const RANGES: [ChartRange, string][] = [['1d', '1D'], ['5d', '5D'], ['1mo', '1M'], ['6mo', '6M']]
const ts = (iso: string) => Math.floor(new Date(iso).getTime() / 1000)
const sign = (n: number | null | undefined) => (n == null ? '' : n > 0 ? 'pos' : n < 0 ? 'neg' : '')

export function Detail({ symbol, onTraded, onAsk }: { symbol: string; onTraded: () => void; onAsk: (q: string) => void }) {
  const [view, setView] = useState<SymbolView | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [range, setRange] = useState<ChartRange>('1d')
  const [other, setOther] = useState<{ range: ChartRange; bars: Bar[] } | null>(null)
  const [act, setAct] = useState<Activity | null>(null)
  const [odds, setOdds] = useState<Odds | null>(null)
  const [oddsBusy, setOddsBusy] = useState(false)
  const [oddsErr, setOddsErr] = useState<string | null>(null)

  const loadAct = useCallback(() => api.activity(symbol).then(setAct).catch(() => {}), [symbol])

  useEffect(() => {
    let live = true
    setView(null); setOdds(null); setErr(null); setOddsErr(null); setRange('1d'); setAct(null)
    const load = () => api.symbol(symbol).then(v => live && setView(v)).catch(e => live && setErr(String(e.message ?? e)))
    load(); loadAct()
    const a = setInterval(load, 20_000)
    const b = setInterval(loadAct, 10_000)
    return () => { live = false; clearInterval(a); clearInterval(b) }
  }, [symbol, loadAct])

  useEffect(() => {
    if (range === '1d') return
    let live = true
    setOther(null)
    api.chart(symbol, range).then(c => live && setOther({ range, bars: c.bars })).catch(e => live && setErr(String(e.message)))
    return () => { live = false }
  }, [symbol, range])

  const position = act?.open[0] ?? null
  const bars = range === '1d' ? view?.bars ?? [] : other?.range === range ? other.bars : []

  const levels = useMemo<Level[]>(() => {
    if (!view) return []
    const l: Level[] = []
    if (position) {
      l.push({ price: position.entry_price, label: `you ${position.qty} @`, kind: 'position' },
        { price: position.stop, label: 'your stop', kind: 'stop' }, { price: position.target, label: 'your target', kind: 'target' })
      return l
    }
    if (range !== '1d') return l
    if (view.or_high != null) l.push({ price: view.or_high, label: 'range high', kind: 'range' })
    if (view.or_low != null) l.push({ price: view.or_low, label: 'range low', kind: 'range' })
    if (view.plan) {
      l.push({ price: view.plan.entry, label: 'entry', kind: 'entry' },
        { price: view.plan.stop, label: 'stop', kind: 'stop' }, { price: view.plan.target, label: 'target', kind: 'target' })
    }
    return l
  }, [view, position, range])

  const marks = useMemo<Mark[]>(() => {
    const m: Mark[] = []
    if (range === '1d' && view?.trigger) {
      const b = view.bars[view.trigger.bar_index]
      if (b) m.push({ time: b.time, kind: 'trigger', text: 'signal' })
    }
    for (const t of [...(act?.open ?? []), ...(act?.closed ?? [])]) {
      m.push({ time: ts(t.entry_time), kind: 'buy', text: `buy ${t.qty}` })
      if (t.exit_time) m.push({ time: ts(t.exit_time), kind: (t.r_multiple ?? 0) > 0 ? 'sell-win' : 'sell-loss', text: fmt.r(t.r_multiple) })
    }
    return m
  }, [view, act, range])

  const runOdds = async () => {
    setOddsBusy(true); setOddsErr(null)
    try { setOdds(await api.odds(symbol)) } catch (e) { setOddsErr(String((e as Error).message)) } finally { setOddsBusy(false) }
  }

  if (err && !view) return <div className="card error">Could not load {symbol}: {err}</div>
  if (!view) return <div className="card muted">Loading {symbol}…</div>
  const tm = timing(view)
  const st = view.stats

  return (
    <section className="detail">
      <header className="sp-head">
        <div className="sp-title">
          <h2>{view.symbol} <span className="muted sp-name">{view.name}</span></h2>
          <div className="sp-price">
            <span className="big-price">{fmt.px(view.last)}</span>
            <span className={sign(st?.chg_day)}>{fmt.pct(st?.chg_day)} today</span>
          </div>
        </div>
        <div className="sp-changes" aria-label="Price change">
          {([['5m', st?.chg_5m], ['30m', st?.chg_30m], ['Day', st?.chg_day]] as [string, number | null][]).map(([k, v]) => (
            <div key={k}><span className="muted small">{k}</span><b className={sign(v)}>{fmt.pct(v)}</b></div>
          ))}
        </div>
        <button className="btn" onClick={() => onAsk(`Should I trade ${view.symbol} right now? Walk me through the setup.`)}>
          Ask Bunji about {view.symbol}
        </button>
      </header>

      <dl className="sp-strip">
        <div><dt>Day range</dt><dd>{fmt.px(st?.day_low)} – {fmt.px(st?.day_high)}</dd></div>
        <div><dt>$ volume</dt><dd>${fmt.big(st?.dollar_volume)}</dd></div>
        <div><dt>Rel. volume</dt><dd>{view.rvol != null ? `${view.rvol.toFixed(2)}×` : '—'}</dd></div>
        <div><dt>Opening range</dt><dd>{fmt.px(view.or_low)} – {fmt.px(view.or_high)}</dd></div>
        <div><dt>Setup</dt><dd><span className={`pill ${tm.tone}`}>{tm.label}</span></dd></div>
      </dl>

      <div className="sp-grid">
        <div className="stack">
          <div className="card">
            <div className="toolbar">
              <div className="seg" role="tablist" aria-label="Chart range">
                {RANGES.map(([k, label]) => (
                  <button key={k} role="tab" aria-selected={range === k} className={range === k ? 'on' : ''} onClick={() => setRange(k)}>{label}</button>
                ))}
              </div>
              <span className="spacer" />
              <span className="muted small">{range === '1d' ? `${view.date} · 5-min` : range === '5d' ? '15-min' : 'daily'} · Yahoo, can lag</span>
            </div>
            {range !== '1d' && other?.range !== range
              ? <div className="chart-wait muted">Loading chart…</div>
              : <PriceChart bars={bars} levels={levels} marks={marks} daily={range === '1mo' || range === '6mo'}
                  fitKey={`${symbol}-${range}`} />}
            <ul className="legend chart-legend">
              <li><i style={{ background: 'var(--accent)' }} />▲ signal / your buy</li>
              <li><i style={{ background: 'var(--up)' }} />▼ sold for a gain</li>
              <li><i style={{ background: 'var(--down)' }} />▼ sold for a loss</li>
            </ul>
          </div>

          <div className="grid-cards">
            <div className="card">
              <h3>Timing</h3>
              <dl className="kv">
                <dt>Trigger</dt><dd>{view.trigger ? `${view.trigger.time} ET at ${fmt.px(view.trigger.price)}` : '—'}</dd>
                <dt>Rel. volume</dt><dd>{view.rvol != null ? `${view.rvol.toFixed(2)}× normal for this time` : '—'}</dd>
                {view.trigger?.vol_x_range != null && <><dt>Trigger bar</dt><dd>{view.trigger.vol_x_range}× the range bars' volume</dd></>}
                <dt>Entry window</dt><dd>{view.session.no_entries_before}–{view.session.no_entries_after} ET, flat by {view.session.flat_by}</dd>
              </dl>
            </div>
            {view.plan && (
              <div className="card">
                <h3>Bunji's plan</h3>
                <dl className="kv">
                  <dt>Entry</dt><dd>{fmt.px(view.plan.entry)}</dd>
                  <dt>Stop</dt><dd>{fmt.px(view.plan.stop)} <span className="muted small">range midpoint</span></dd>
                  <dt>Target</dt><dd>{fmt.px(view.plan.target)} <span className="muted small">{view.plan.target_r}R</span></dd>
                  <dt>Now</dt><dd>{fmt.r(view.r_now)} from entry</dd>
                </dl>
                <button className="btn" onClick={runOdds} disabled={oddsBusy}>{oddsBusy ? 'Running 10,000 replays…' : 'Run the odds'}</button>
                {oddsErr && <p className="error small">{oddsErr}</p>}
              </div>
            )}
          </div>
          {odds && <OddsCard odds={odds} />}
          {act && <History act={act} />}
        </div>

        <aside className="sp-aside">
          <TradePanel view={view} act={act} onChanged={() => { loadAct(); onTraded() }} />
        </aside>
      </div>
    </section>
  )
}

// ---------- the trade panel (fomo-style, always beside the chart) ----------
function TradePanel({ view, act, onChanged }: { view: SymbolView; act: Activity | null; onChanged: () => void }) {
  const position = act?.open[0] ?? null
  return (
    <div className="card trade-panel">
      <div className="tp-head">
        <h3>Trade {view.symbol}</h3>
        <span className="badge">PAPER</span>
      </div>
      {act && (
        <dl className="tp-account">
          <div><dt>Cash</dt><dd>{fmt.usd(act.account.cash)}</dd></div>
          <div><dt>Trades today</dt><dd>{act.today.entries}</dd></div>
          <div><dt>Risk used</dt><dd>{fmt.usd(act.today.risk_used)}</dd></div>
        </dl>
      )}
      {position && <PositionCard t={position} onChanged={onChanged} />}
      {act?.pending.map(o => (
        <div key={o.id} className="tp-pending">
          <span>Limit buy {o.qty} @ {fmt.px(o.limit_price)} working</span>
          <button className="btn small" onClick={() => api.cancel(o.id).then(onChanged)}>Cancel</button>
        </div>
      ))}
      {!position && !act?.pending.length && <BuyBox view={view} onChanged={onChanged} />}
      {(position || !!act?.pending.length) && (
        <p className="muted small">One position per stock at a time (your rules: no adding to a trade).</p>
      )}
    </div>
  )
}

function PositionCard({ t, onChanged }: { t: Trade; onChanged: () => void }) {
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const last = t.last ?? t.entry_price
  // where the price sits between stop (0%) and target (100%)
  const pct = Math.max(0, Math.min(100, (100 * (last - t.stop)) / (t.target - t.stop)))
  const entryPct = (100 * (t.entry_price - t.stop)) / (t.target - t.stop)
  const sell = async () => {
    setBusy(true)
    try { await api.close(t.id); onChanged() } finally { setBusy(false); setConfirm(false) }
  }
  return (
    <div className="position">
      <div className="pos-top">
        <div>
          <div className="muted small">You hold</div>
          <b>{t.qty} @ {fmt.px(t.entry_price)}</b>
        </div>
        <div className="pos-pnl">
          <b className={sign(t.unrealized)}>{fmt.usd(t.unrealized)}</b>
          <span className={sign(t.r_now)}>{fmt.r(t.r_now)}</span>
        </div>
      </div>
      <div className="range-bar" role="img" aria-label={`Price ${fmt.px(last)} between stop ${fmt.px(t.stop)} and target ${fmt.px(t.target)}`}>
        <div className="rb-fill" style={{ width: `${pct}%` }} />
        <div className="rb-entry" style={{ left: `${entryPct}%` }} title={`entry ${fmt.px(t.entry_price)}`} />
        <div className="rb-now" style={{ left: `${pct}%` }} />
      </div>
      <div className="rb-labels small">
        <span className="neg">Stop {fmt.px(t.stop)}</span>
        <span className="muted">Now {fmt.px(last)}</span>
        <span className="pos">Target {fmt.px(t.target)}</span>
      </div>
      <p className="muted small">Bought {fmt.time(t.entry_time)} ET · {t.source === 'auto' ? 'auto-trader' : 'you'} · out by the flat-by time automatically</p>
      {!confirm
        ? <button className="btn sell wide" onClick={() => setConfirm(true)}>Sell {t.qty} now</button>
        : (
          <div className="confirm">
            <span>Sell {t.qty} {t.symbol} at market (paper)?</span>
            <button className="btn sell" onClick={sell} disabled={busy}>{busy ? 'Selling…' : 'Yes, sell'}</button>
            <button className="btn" onClick={() => setConfirm(false)}>Keep it</button>
          </div>
        )}
    </div>
  )
}

function BuyBox({ view, onChanged }: { view: SymbolView; onChanged: () => void }) {
  const hasPlan = !!view.plan
  const [mode, setMode] = useState<'plan' | 'custom'>(hasPlan ? 'plan' : 'custom')
  const [type, setType] = useState<'market' | 'limit'>('market')
  const [stop, setStop] = useState(view.plan?.stop?.toString() ?? '')
  const [targetMode, setTargetMode] = useState<'r' | 'price'>('r')
  const [targetR, setTargetR] = useState('2')
  const [target, setTarget] = useState('')
  const [limit, setLimit] = useState(view.plan?.entry?.toString() ?? view.last?.toFixed(2) ?? '')
  const [pv, setPv] = useState<Preview | null>(null)
  const [pvErr, setPvErr] = useState<string | null>(null)
  const [odds, setOdds] = useState<Odds | null>(null)
  const [oddsBusy, setOddsBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const order = useCallback(() => {
    if (mode === 'plan' && view.plan) {
      return { symbol: view.symbol, stop: view.plan.stop, target_r: view.plan.target_r, type: 'market' as const, setup: 'ORB 15m' }
    }
    return {
      symbol: view.symbol, stop: Number(stop), type,
      ...(targetMode === 'r' ? { target_r: Number(targetR) } : { target: Number(target) }),
      limit_price: type === 'limit' ? Number(limit) : undefined, setup: 'manual',
    }
  }, [mode, view, stop, type, targetMode, targetR, target, limit])

  const valid = mode === 'plan' ? hasPlan
    : Number(stop) > 0 && (targetMode === 'r' ? Number(targetR) > 0 : Number(target) > 0) && (type === 'market' || Number(limit) > 0)

  useEffect(() => {
    setOdds(null)
    if (!valid) { setPv(null); return }
    const id = setTimeout(() => {
      api.preview(order()).then(p => { setPv(p); setPvErr(null) }).catch(e => { setPv(null); setPvErr(e.message) })
    }, 300)
    return () => clearTimeout(id)
  }, [valid, order])

  const checkOdds = async () => {
    if (!pv) return
    setOddsBusy(true)
    try { setOdds(await api.odds(view.symbol, { entry: pv.entry, stop: pv.stop, target: pv.target })) }
    catch (e) { setMsg({ ok: false, text: `Odds: ${(e as Error).message}` }) }
    finally { setOddsBusy(false) }
  }

  const buy = async () => {
    setBusy(true); setMsg(null)
    try {
      const r = await api.order(order())
      if (r.ok) { setMsg({ ok: true, text: `Bought ${r.preview.qty} ${view.symbol} (paper)` }); onChanged() }
      else setMsg({ ok: false, text: `Blocked: ${r.preview.risk.reasons.join('; ')}` })
    } catch (e) { setMsg({ ok: false, text: String((e as Error).message) }) } finally { setBusy(false) }
  }

  return (
    <div className="buybox">
      <div className="seg full" role="tablist" aria-label="Order plan">
        <button role="tab" aria-selected={mode === 'plan'} className={mode === 'plan' ? 'on' : ''} disabled={!hasPlan}
          onClick={() => setMode('plan')} title={hasPlan ? '' : 'No signal yet today'}>Bunji's plan</button>
        <button role="tab" aria-selected={mode === 'custom'} className={mode === 'custom' ? 'on' : ''} onClick={() => setMode('custom')}>My own</button>
      </div>

      {mode === 'plan' && view.plan && (
        <p className="small muted">Buy now at market. Stop {fmt.px(view.plan.stop)} (range midpoint), target {view.plan.target_r}R above your fill.</p>
      )}
      {mode === 'custom' && (
        <div className="bb-fields">
          <div className="seg">
            <button className={type === 'market' ? 'on' : ''} onClick={() => setType('market')}>Market</button>
            <button className={type === 'limit' ? 'on' : ''} onClick={() => setType('limit')}>Limit</button>
          </div>
          {type === 'limit' && <label>Limit price <input type="number" step="0.01" value={limit} onChange={e => setLimit(e.target.value)} /></label>}
          <label>Stop <input type="number" step="0.01" value={stop} onChange={e => setStop(e.target.value)} placeholder="required" /></label>
          <label>Target
            <span className="inline">
              {targetMode === 'r'
                ? <input type="number" step="0.5" min="0.5" value={targetR} onChange={e => setTargetR(e.target.value)} aria-label="Target in R" />
                : <input type="number" step="0.01" value={target} onChange={e => setTarget(e.target.value)} aria-label="Target price" />}
              <span className="seg">
                <button className={targetMode === 'r' ? 'on' : ''} onClick={() => setTargetMode('r')}>R</button>
                <button className={targetMode === 'price' ? 'on' : ''} onClick={() => setTargetMode('price')}>$</button>
              </span>
            </span>
          </label>
        </div>
      )}

      {pvErr && <p className="error small">{pvErr}</p>}
      {pv && (
        <dl className="bb-preview">
          <div><dt>Fill ≈</dt><dd>{fmt.px(pv.entry)}</dd></div>
          <div><dt>Shares</dt><dd>{pv.qty} <span className="muted small">{pv.sizing.binding}</span></dd></div>
          <div><dt>Target</dt><dd>{fmt.px(pv.target)}</dd></div>
          <div><dt>Max loss</dt><dd className="neg">{fmt.usd(pv.max_loss)}</dd></div>
          <div><dt>Reward:risk</dt><dd>{pv.reward_risk ?? '—'}</dd></div>
          <div><dt>Cost</dt><dd>{fmt.usd(pv.qty * pv.entry)}</dd></div>
        </dl>
      )}
      {pv && (pv.risk.ok
        ? <p><span className="pill go">Risk check: PASS</span></p>
        : <ul className="reasons">{pv.risk.reasons.map(r => <li key={r}>{r}</li>)}</ul>)}
      {pv?.risk.warnings.map(w => <p key={w}><span className="pill late">{w}</span></p>)}

      {pv?.risk.ok && (odds
        ? <p className="small">
            Odds: <b className="pos">{odds.target_first}%</b> target first, <b className="neg">{odds.stop_first}%</b> stop first ·{' '}
            {odds.net_r > 0 ? <span className="pill go">edge {fmt.r(odds.net_r)}</span> : <span className="pill off">no edge {fmt.r(odds.net_r)}</span>}
          </p>
        : <button className="btn wide" onClick={checkOdds} disabled={oddsBusy}>{oddsBusy ? 'Running 10,000 replays…' : 'Check the odds first'}</button>)}

      <button className="btn buy wide" onClick={buy} disabled={busy || !pv?.risk.ok}>
        {busy ? 'Buying…' : pv ? `Buy ${pv.qty} ${view.symbol}` : `Buy ${view.symbol}`}
      </button>
      {msg && <p className={msg.ok ? 'pos' : 'error'}>{msg.text}</p>}
    </div>
  )
}

// ---------- history in this stock ----------
function History({ act }: { act: Activity }) {
  if (!act.closed.length && !act.signals.length) return null
  const s = act.summary
  return (
    <div className="card">
      <h3>Your record in {act.symbol}</h3>
      {s.trades > 0 && (
        <p className="small">
          {s.trades} paper trade{s.trades === 1 ? '' : 's'} · {s.wins} won · <b className={sign(s.total_r)}>{fmt.r(s.total_r)}</b> ·{' '}
          <b className={sign(s.pnl)}>{fmt.usd(s.pnl)}</b>
        </p>
      )}
      {act.closed.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Day</th><th>Bought</th><th>Sold</th><th>Why</th><th className="num">R</th><th className="num">P&L</th><th>By</th></tr></thead>
            <tbody>
              {act.closed.map(t => (
                <tr key={t.id}>
                  <td>{fmt.dt(t.entry_time).split(',')[0]}</td>
                  <td>{t.qty} @ {fmt.px(t.entry_price)} <span className="muted small">{fmt.time(t.entry_time)}</span></td>
                  <td>{fmt.px(t.exit_price)} <span className="muted small">{fmt.time(t.exit_time)}</span></td>
                  <td>{t.exit_reason}</td>
                  <td className={`num ${sign(t.r_multiple)}`}>{fmt.r(t.r_multiple)}</td>
                  <td className={`num ${sign(t.pnl)}`}>{fmt.usd(t.pnl)}</td>
                  <td className="muted small">{t.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {act.signals.length > 0 && (
        <p className="muted small">Bunji's signals here: {act.signals.slice(0, 8).map(x => `${fmt.dt(x.at)} @ ${fmt.px(x.trigger_price)}`).join(' · ')}</p>
      )}
    </div>
  )
}

export function OddsCard({ odds }: { odds: Odds }) {
  const bars = [
    { k: 'Target first', v: odds.target_first, c: 'var(--up)' },
    { k: 'Stop first', v: odds.stop_first, c: 'var(--down)' },
    { k: `Neither by ${odds.until}`, v: odds.neither, c: 'var(--text-3)' },
  ]
  const tone = odds.verdict.includes('target') ? 'go' : odds.verdict.includes('stop') ? 'off' : 'wait'
  return (
    <div className="card">
      <h3>Odds <span className="muted small">{odds.replays.toLocaleString()} replays · seed {odds.seed} · {odds.sessions} past sessions</span></h3>
      <div className="stackbar" role="img" aria-label={bars.map(b => `${b.k} ${b.v}%`).join(', ')}>
        {bars.map(b => <div key={b.k} style={{ width: `${b.v}%`, background: b.c }} title={`${b.k}: ${b.v}%`} />)}
      </div>
      <ul className="legend">
        {bars.map(b => <li key={b.k}><i style={{ background: b.c }} />{b.k} <b>{b.v}%</b></li>)}
      </ul>
      <dl className="kv">
        <dt>Average R</dt><dd>{fmt.r(odds.avg_r)} − costs {odds.cost_r.toFixed(3)}R = <b>{fmt.r(odds.net_r)}</b></dd>
        <dt>Close (5–95%)</dt><dd>{fmt.px(odds.close_p5)} – {fmt.px(odds.close_p95)}, median {fmt.px(odds.close_median)}</dd>
        <dt>History</dt><dd>fired {odds.history.fired}×: {odds.history.target} target, {odds.history.stop} stop, {odds.history.neither} neither
          {odds.history.avg_r != null && ` (avg ${fmt.r(odds.history.avg_r)})`}</dd>
      </dl>
      <p>
        <span className={`pill ${tone}`}>{odds.verdict}</span>{' '}
        {odds.net_r > 0
          ? <span className="pill go">Positive after costs ({fmt.r(odds.net_r)})</span>
          : <span className="pill off">No edge after costs ({fmt.r(odds.net_r)}): consider passing</span>}
      </p>
      <p className="muted small">Built from this stock's last 60 days of bars. Not a prediction: news and earnings can do things those days never did.</p>
    </div>
  )
}
