import { fmt, type Market as MarketT, type Trend } from '../api'

export function Market({ data, err }: { data: MarketT | null; err: string | null }) {
  if (err) return <div className="card error">{err}</div>
  if (!data) return <div className="card muted">Reading the market…</div>
  const tone = data.regime === 'risk-on' ? 'go' : data.regime === 'risk-off' ? 'off' : 'wait'
  return (
    <section className="stack">
      <div className="card">
        <h3>Market first <span className={`pill ${tone}`}>{data.regime}</span></h3>
        {data.notes.map(n => <p key={n}>{n}</p>)}
        <p className="muted small">The same setup works in some markets and fails in others. Risk-on = SPY and QQQ above their 20-day average and VWAP.</p>
        <TrendTable rows={data.indexes} />
      </div>
      <div className="card">
        <h3>Sectors <span className="muted small">strongest first</span></h3>
        <TrendTable rows={data.sectors} named />
      </div>
    </section>
  )
}

function TrendTable({ rows, named }: { rows: Trend[]; named?: boolean }) {
  return (
    <table>
      <thead><tr><th>Symbol</th>{named && <th>Sector</th>}<th className="num">Last</th><th className="num">Today</th><th className="num">5 days</th>
        <th className="num">vs 20-day</th><th className="num">vs 50-day</th><th>VWAP</th></tr></thead>
      <tbody>
        {rows.map(r => (
          <tr key={r.symbol}>
            <td><b>{r.symbol}</b></td>{named && <td>{r.name}</td>}
            <td className="num">{fmt.px(r.last)}</td>
            {[r.day_pct, r.five_day_pct, r.vs_ma20_pct, r.vs_ma50_pct].map((v, i) =>
              <td key={i} className={`num ${(v ?? 0) >= 0 ? 'pos' : 'neg'}`}>{fmt.pct(v)}</td>)}
            <td className="small">{r.above_vwap == null ? '—' : r.above_vwap ? '▲ above' : '▼ below'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
