import { useState } from 'react'
import { api, fmt, type PaperState } from '../api'
import { EquityChart } from '../components/PriceChart'

export function Paper({ state, refresh, onOpen }: { state: PaperState | null; refresh: () => void; onOpen: (s: string) => void }) {
  const [busy, setBusy] = useState(false)
  if (!state) return <div className="card muted">Loading the paper account…</div>
  const { account: a, stats: s } = state
  const act = async (fn: () => Promise<unknown>) => { setBusy(true); try { await fn() } finally { setBusy(false); refresh() } }

  return (
    <section className="stack">
      <div className="tiles">
        <Tile label="Equity" value={fmt.usd(a.equity)} sub={`started ${fmt.usd(a.starting_cash)}`} />
        <Tile label="Total P&L" value={fmt.usd(a.pnl_total)} tone={a.pnl_total >= 0 ? 'pos' : 'neg'} sub="simulated" />
        <Tile label="Cash" value={fmt.usd(a.cash)} />
        <Tile label="Today" value={`${state.today.entries} trades`} sub={`${fmt.usd(state.today.risk_used)} risked`} />
        <Tile label="Win rate" value={s.trades ? `${s.win_rate}%` : '—'} sub={`${s.trades} closed`} />
        <Tile label="Expectancy" value={fmt.r(s.expectancy_r)} sub="avg R per trade" />
      </div>

      <div className="card auto">
        <div>
          <h3>Auto-trader (paper)</h3>
          <p className="muted small">When on, Bunji takes every fresh ORB trigger on paper (triggered in the last 10 minutes, not more than 0.5R past entry),
            sized and risk-checked by your rules, with the stop and target as a bracket. This measures how the strategy
            really performs on live prices. It never touches a real broker.</p>
        </div>
        <label className="switch">
          <input type="checkbox" checked={!!a.auto_enabled} disabled={busy}
            onChange={e => act(() => api.auto(e.target.checked, !!a.auto_require_edge))} />
          <span>{a.auto_enabled ? 'ON' : 'OFF'}</span>
        </label>
        <label className="small">
          <input type="checkbox" checked={!!a.auto_require_edge} disabled={busy}
            onChange={e => act(() => api.auto(!!a.auto_enabled, e.target.checked))} />
          Only take trades whose odds show a positive edge after costs
        </label>
      </div>

      <div className="card">
        <h3>Open positions</h3>
        <table>
          <thead><tr><th>Symbol</th><th>Source</th><th className="num">Qty</th><th className="num">Entry</th><th className="num">Last</th>
            <th className="num">Stop</th><th className="num">Target</th><th className="num">Now</th><th className="num">Unrealized</th><th /></tr></thead>
          <tbody>
            {state.open.map(t => (
              <tr key={t.id}>
                <td><a onClick={() => onOpen(t.symbol)}><b>{t.symbol}</b></a> <span className="muted small">{fmt.time(t.entry_time)}</span></td>
                <td className="small">{t.source}</td>
                <td className="num">{t.qty}</td><td className="num">{fmt.px(t.entry_price)}</td><td className="num">{fmt.px(t.last)}</td>
                <td className="num">{fmt.px(t.stop)}</td><td className="num">{fmt.px(t.target)}</td>
                <td className={`num ${(t.r_now ?? 0) >= 0 ? 'pos' : 'neg'}`}>{fmt.r(t.r_now)}</td>
                <td className={`num ${(t.unrealized ?? 0) >= 0 ? 'pos' : 'neg'}`}>{fmt.usd(t.unrealized)}</td>
                <td><button className="btn small" disabled={busy} onClick={() => act(() => api.close(t.id))}>Close</button></td>
              </tr>
            ))}
            {!state.open.length && <tr><td colSpan={10} className="muted empty">No open paper positions.</td></tr>}
          </tbody>
        </table>
        {!!state.pending.length && <>
          <h3>Working orders</h3>
          <table>
            <thead><tr><th>Symbol</th><th>Type</th><th className="num">Qty</th><th className="num">Limit</th><th className="num">Stop</th><th className="num">Target</th><th>Placed</th><th /></tr></thead>
            <tbody>{state.pending.map(o => (
              <tr key={o.id}><td><b>{o.symbol}</b></td><td>{o.type}</td><td className="num">{o.qty}</td><td className="num">{fmt.px(o.limit_price)}</td>
                <td className="num">{fmt.px(o.stop)}</td><td className="num">{fmt.px(o.target)}</td><td>{fmt.time(o.created_at)}</td>
                <td><button className="btn small" disabled={busy} onClick={() => act(() => api.cancel(o.id))}>Cancel</button></td></tr>
            ))}</tbody>
          </table>
        </>}
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Equity</h3>
          <EquityChart points={s.equity_curve ?? []} start={a.starting_cash} />
        </div>
        <div className="card">
          <h3>How accurate is it?</h3>
          {s.trades ? (
            <dl className="kv">
              <dt>Closed trades</dt><dd>{s.trades}</dd>
              <dt>Win rate</dt><dd>{s.win_rate}%</dd>
              <dt>Avg win / avg loss</dt><dd>{fmt.r(s.avg_win_r)} / {fmt.r(s.avg_loss_r)}</dd>
              <dt>Expectancy</dt><dd>{fmt.r(s.expectancy_r)} per trade</dd>
              <dt>Profit factor</dt><dd>{s.profit_factor ?? '—'}</dd>
              <dt>Max drawdown</dt><dd>{fmt.usd(s.max_drawdown)}</dd>
              <dt>Exits</dt><dd>{Object.entries(s.exits ?? {}).map(([k, v]) => `${k} ${v}`).join(' · ')}</dd>
              {s.calibration && <>
                <dt>Odds said target first</dt><dd>{s.calibration.predicted_target_pct}% → happened {s.calibration.actual_target_pct}%</dd>
                <dt>Odds said avg R</dt><dd>{fmt.r(s.calibration.predicted_avg_r)} → got {fmt.r(s.calibration.actual_avg_r)}
                  <span className="muted small"> ({s.calibration.trades} trades)</span></dd>
              </>}
            </dl>
          ) : <p className="muted">No closed trades yet. Judge it over 50–100 trades, not a handful.</p>}
          {s.trades > 0 && s.trades < 50 && <p className="muted small">Only {s.trades} {s.trades === 1 ? 'trade' : 'trades'}: too few to call an edge either way.</p>}
        </div>
      </div>

      <div className="card">
        <div className="toolbar">
          <h3>Closed trades</h3><span className="spacer" />
          <a className="btn small" href="/api/paper/export.csv" download="paper_trades.csv">Export CSV</a>
          <button className="btn small danger" disabled={busy} onClick={() => {
            const v = prompt('Reset the paper account? All simulated trades are deleted. Starting cash:', String(a.starting_cash))
            if (v) act(() => api.reset(Number(v)))
          }}>Reset account</button>
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Symbol</th><th>Source</th><th>In</th><th>Out</th><th className="num">Qty</th><th className="num">Entry</th>
              <th className="num">Exit</th><th>Why</th><th className="num">R</th><th className="num">P&L</th><th className="num">Odds (target first)</th></tr></thead>
            <tbody>
              {state.closed.map(t => (
                <tr key={t.id}>
                  <td><b>{t.symbol}</b></td><td className="small">{t.source}</td>
                  <td className="small">{fmt.dt(t.entry_time)}</td><td className="small">{fmt.time(t.exit_time)}</td>
                  <td className="num">{t.qty}</td><td className="num">{fmt.px(t.entry_price)}</td><td className="num">{fmt.px(t.exit_price)}</td>
                  <td className="small">{t.exit_reason}</td>
                  <td className={`num ${(t.r_multiple ?? 0) >= 0 ? 'pos' : 'neg'}`}>{fmt.r(t.r_multiple)}</td>
                  <td className={`num ${(t.pnl ?? 0) >= 0 ? 'pos' : 'neg'}`}>{fmt.usd(t.pnl)}</td>
                  <td className="num small">{t.odds ? `${t.odds.target_first}%` : '—'}</td>
                </tr>
              ))}
              {!state.closed.length && <tr><td colSpan={11} className="muted empty">None yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3>Activity</h3>
        <ul className="log">
          {state.events.map(e => <li key={e.id}><span className="muted small">{fmt.dt(e.at)}</span> <span className={`tag ${e.kind}`}>{e.kind}</span> {e.message}</li>)}
        </ul>
      </div>
    </section>
  )
}

function Tile({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: 'pos' | 'neg' }) {
  return <div className="tile"><div className="muted small">{label}</div><div className={`tile-v ${tone ?? ''}`}>{value}</div>{sub && <div className="muted small">{sub}</div>}</div>
}
