import { useEffect, useMemo, useState } from 'react'
import { api, fmt, type Odds, type Preview, type SymbolView } from '../api'
import { PriceChart, type Level } from '../components/PriceChart'
import { timing } from './Signals'

export function Detail({ symbol, onTraded }: { symbol: string; onTraded: () => void }) {
  const [view, setView] = useState<SymbolView | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [odds, setOdds] = useState<Odds | null>(null)
  const [oddsBusy, setOddsBusy] = useState(false)
  const [oddsErr, setOddsErr] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    setView(null); setOdds(null); setErr(null); setOddsErr(null)
    const load = () => api.symbol(symbol).then(v => live && setView(v)).catch(e => live && setErr(String(e.message ?? e)))
    load()
    const id = setInterval(load, 30_000)
    return () => { live = false; clearInterval(id) }
  }, [symbol])

  const levels = useMemo<Level[]>(() => {
    if (!view) return []
    const l: Level[] = []
    if (view.or_high != null) l.push({ price: view.or_high, label: 'range high', kind: 'range' })
    if (view.or_low != null) l.push({ price: view.or_low, label: 'range low', kind: 'range' })
    if (view.plan) {
      l.push({ price: view.plan.entry, label: 'entry', kind: 'entry' },
        { price: view.plan.stop, label: 'stop', kind: 'stop' }, { price: view.plan.target, label: 'target', kind: 'target' })
    }
    return l
  }, [view])
  const triggerTs = useMemo(() => {
    if (!view?.trigger) return undefined
    const b = view.bars[view.trigger.bar_index]
    return b?.time
  }, [view])

  const runOdds = async () => {
    setOddsBusy(true); setOddsErr(null)
    try { setOdds(await api.odds(symbol)) } catch (e) { setOddsErr(String((e as Error).message)) } finally { setOddsBusy(false) }
  }

  if (err) return <div className="card error">Could not load {symbol}: {err}</div>
  if (!view) return <div className="card muted">Loading {symbol}…</div>
  const tm = timing(view)

  return (
    <section className="detail">
      <header className="detail-head">
        <div>
          <h2>{view.symbol} <span className="muted">{view.name}</span></h2>
          <div className="muted small">{view.date} · 5-minute bars · Yahoo (free, can lag)</div>
        </div>
        <div className="big-price">
          {fmt.px(view.last)} <span className={(view.last ?? 0) >= (view.prev_close ?? 0) ? 'pos' : 'neg'}>
            {view.prev_close ? fmt.pct(100 * ((view.last ?? 0) / view.prev_close - 1)) : ''}</span>
        </div>
      </header>
      <div className="grid-2">
        <div className="card">
          <PriceChart bars={view.bars} levels={levels} triggerTime={triggerTs} />
        </div>
        <div className="stack">
          <div className="card">
            <h3>Timing</h3>
            <p><span className={`pill ${tm.tone}`}>{tm.label}</span></p>
            <dl className="kv">
              <dt>Opening range</dt><dd>{fmt.px(view.or_low)} – {fmt.px(view.or_high)}</dd>
              <dt>Trigger</dt><dd>{view.trigger ? `${view.trigger.time} ET at ${fmt.px(view.trigger.price)}` : '—'}</dd>
              <dt>Relative volume</dt><dd>{view.rvol != null ? `${view.rvol.toFixed(2)}× normal for this time` : '—'}</dd>
              {view.trigger?.vol_x_range != null && <><dt>Trigger bar volume</dt><dd>{view.trigger.vol_x_range}× the range bars</dd></>}
              <dt>Entry window</dt><dd>{view.session.no_entries_before}–{view.session.no_entries_after} ET, flat by {view.session.flat_by}</dd>
            </dl>
          </div>
          {view.plan && (
            <div className="card">
              <h3>Plan (set before entry)</h3>
              <dl className="kv">
                <dt>Entry</dt><dd>{fmt.px(view.plan.entry)}</dd>
                <dt>Stop</dt><dd>{fmt.px(view.plan.stop)} <span className="muted small">range midpoint</span></dd>
                <dt>Target</dt><dd>{fmt.px(view.plan.target)} <span className="muted small">{view.plan.target_r}R</span></dd>
                <dt>Risk / share</dt><dd>{fmt.px(view.plan.risk_per_share)}</dd>
                <dt>Now</dt><dd>{fmt.r(view.r_now)} from entry</dd>
              </dl>
              <button className="btn" onClick={runOdds} disabled={oddsBusy}>{oddsBusy ? 'Running 10,000 replays…' : 'Run the odds'}</button>
              {oddsErr && <p className="error small">{oddsErr}</p>}
            </div>
          )}
          {odds && <OddsCard odds={odds} />}
        </div>
      </div>
      <PaperTicket view={view} odds={odds} onTraded={onTraded} />
    </section>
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

function PaperTicket({ view, odds, onTraded }: { view: SymbolView; odds: Odds | null; onTraded: () => void }) {
  const [type, setType] = useState<'market' | 'limit'>('market')
  const [stop, setStop] = useState(view.plan?.stop?.toString() ?? '')
  const [target, setTarget] = useState(view.plan?.target?.toString() ?? '')
  const [limit, setLimit] = useState(view.plan?.entry?.toString() ?? '')
  const [pv, setPv] = useState<Preview | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const order = () => ({ symbol: view.symbol, stop: Number(stop), target: Number(target), type,
    limit_price: type === 'limit' ? Number(limit) : undefined, setup: view.plan ? 'ORB 15m' : 'manual' })
  const valid = Number(stop) > 0 && Number(target) > 0 && (type === 'market' || Number(limit) > 0)

  useEffect(() => {
    if (!valid) { setPv(null); return }
    const id = setTimeout(() => { api.preview(order()).then(setPv).catch(e => setMsg({ ok: false, text: e.message })) }, 300)
    return () => clearTimeout(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [type, stop, target, limit, view.symbol])

  const submit = async () => {
    setBusy(true); setMsg(null)
    try {
      const r = await api.order(order())
      if (r.ok) { setMsg({ ok: true, text: `Paper order placed: ${r.preview.qty} ${view.symbol}` }); onTraded() }
      else setMsg({ ok: false, text: `Blocked: ${r.preview.risk.reasons.join('; ')}` })
    } catch (e) { setMsg({ ok: false, text: String((e as Error).message) }) } finally { setBusy(false) }
  }

  return (
    <div className="card ticket">
      <h3>Paper trade <span className="badge">SIMULATED MONEY</span></h3>
      <div className="form-row">
        <div className="seg">
          <button className={type === 'market' ? 'on' : ''} onClick={() => setType('market')}>Market</button>
          <button className={type === 'limit' ? 'on' : ''} onClick={() => setType('limit')}>Limit</button>
        </div>
        {type === 'limit' && <label>Limit <input type="number" step="0.01" value={limit} onChange={e => setLimit(e.target.value)} /></label>}
        <label>Stop <input type="number" step="0.01" value={stop} onChange={e => setStop(e.target.value)} /></label>
        <label>Target <input type="number" step="0.01" value={target} onChange={e => setTarget(e.target.value)} /></label>
      </div>
      {pv && (
        <div className="preview">
          <span>Fill ≈ <b>{fmt.px(pv.entry)}</b>{pv.type === 'market' && <span className="muted small"> (last {fmt.px(pv.last)} + spread/slippage)</span>}</span>
          <span><b>{pv.qty}</b> shares <span className="muted small">({pv.sizing.binding} limit)</span></span>
          <span>Max loss <b>{fmt.usd(pv.max_loss)}</b></span>
          <span>Reward:risk <b>{pv.reward_risk ?? '—'}</b></span>
          {pv.risk.ok ? <span className="pill go">Risk check: PASS</span> : <span className="pill off">BLOCK: {pv.risk.reasons.join('; ')}</span>}
          {pv.risk.warnings.map(w => <span key={w} className="pill late">{w}</span>)}
        </div>
      )}
      {!odds && view.plan && <p className="muted small">Tip: run the odds first. They are saved with the trade so you can compare predicted vs. actual later.</p>}
      <button className="btn primary" onClick={submit} disabled={busy || !pv?.risk.ok}>
        {busy ? 'Placing…' : `Paper ${type === 'market' ? 'buy now' : 'buy limit'}`}
      </button>
      {msg && <p className={msg.ok ? 'pos' : 'error'}>{msg.text}</p>}
    </div>
  )
}
