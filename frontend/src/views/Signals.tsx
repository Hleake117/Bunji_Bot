import { useMemo, useState } from 'react'
import { fmt, type SignalRow, type Signals as SignalsT } from '../api'

const STATUS_LABEL: Record<string, string> = {
  triggered: 'Triggered', waiting: 'Waiting', forming: 'Range forming', expired: 'Expired',
  too_tight: 'Stop too tight', no_data: 'No data', closed: 'Market closed', pre: 'Pre-market',
}

// Timing call for one row: is now a moment to act, or not?
export function timing(r: SignalRow): { label: string; tone: 'go' | 'wait' | 'late' | 'off' } {
  if (r.status === 'triggered' && r.plan) {
    const age = r.minutes_since_trigger ?? 999
    const rn = r.r_now ?? 0
    if (rn <= -1) return { label: 'Failed: back through the stop', tone: 'off' }
    if (age <= 10 && rn <= 0.5) return { label: `Entry window: triggered ${age}m ago`, tone: 'go' }
    if (rn > 0.5) return { label: `Late: already ${fmt.r(rn)} past entry`, tone: 'late' }
    if (rn < 0) return { label: `Back under entry (${fmt.r(rn)})`, tone: 'late' }
    return { label: `Stale: triggered ${age}m ago`, tone: 'late' }
  }
  if (r.status === 'waiting') return { label: r.distance_pct != null ? `${fmt.pct(r.distance_pct)} from range high` : 'Waiting', tone: 'wait' }
  return { label: STATUS_LABEL[r.status] ?? r.status, tone: 'off' }
}

type Filter = 'actionable' | 'triggered' | 'waiting' | 'all'

export function Signals({ data, onOpen, onScan, scanning }:
  { data: SignalsT | null; onOpen: (s: string) => void; onScan: () => void; scanning: boolean }) {
  const [filter, setFilter] = useState<Filter>('actionable')
  const [q, setQ] = useState('')
  // "Look at now": fresh triggers, plus waiting charts within 0.5 % of their range high
  const actionable = (r: SignalRow) => timing(r).tone === 'go' || (r.status === 'waiting' && (r.distance_pct ?? -9) > -0.5)
  const rows = useMemo(() => {
    let rs = data?.rows ?? []
    if (q) rs = rs.filter(r => r.symbol.includes(q.toUpperCase()))
    if (filter === 'actionable') rs = rs.filter(actionable)
    else if (filter !== 'all') rs = rs.filter(r => r.status === filter)
    return rs
  }, [data, filter, q])
  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const r of data?.rows ?? []) c[r.status] = (c[r.status] ?? 0) + 1
    return c
  }, [data])
  const go = (data?.rows ?? []).filter(actionable).length

  return (
    <section>
      <div className="toolbar">
        <div className="seg" role="tablist" aria-label="Filter signals">
          {(['actionable', 'triggered', 'waiting', 'all'] as Filter[]).map(f => (
            <button key={f} role="tab" aria-selected={filter === f} className={filter === f ? 'on' : ''} onClick={() => setFilter(f)}>
              {f === 'actionable' ? `Look at now (${go})` : f === 'all' ? `All (${data?.rows.length ?? 0})` : `${STATUS_LABEL[f]} (${counts[f] ?? 0})`}
            </button>
          ))}
        </div>
        <input className="search" placeholder="Find ticker" value={q} onChange={e => setQ(e.target.value)} aria-label="Find ticker" />
        <span className="spacer" />
        <span className="muted small">
          {data?.as_of ? `Scanned ${data.scanned} symbols at ${fmt.time(data.as_of)} ET${data.failed ? `, ${data.failed} failed` : ''}` : 'No scan yet'}
        </span>
        <button className="btn" onClick={onScan} disabled={scanning}>{scanning ? 'Scanning…' : 'Scan now'}</button>
      </div>
      <p className="muted small">
        Rule: 15-minute opening range; the entry is the first 5-minute bar that <b>closes</b> above the range high
        between {data?.session?.no_entries_before ?? '09:45'} and {data?.session?.no_entries_after ?? '15:30'} ET.
        Stop at the range midpoint, target 2R. A match is a setup, not a prediction.
      </p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Symbol</th><th>Timing</th><th className="num">Last</th><th className="num">Day</th>
              <th className="num">Range high</th><th className="num">Entry</th><th className="num">Stop</th>
              <th className="num">Target</th><th className="num">Rel vol</th><th>Daily setup</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(r => {
              const tm = timing(r)
              return (
                <tr key={r.symbol} onClick={() => onOpen(r.symbol)} className="click" tabIndex={0}
                  onKeyDown={e => e.key === 'Enter' && onOpen(r.symbol)}>
                  <td><b>{r.symbol}</b></td>
                  <td><span className={`pill ${tm.tone}`}>{tm.label}</span>
                    {r.trigger && <span className="muted small"> {r.trigger.time}</span>}</td>
                  <td className="num">{fmt.px(r.last)}</td>
                  <td className={`num ${(r.day_pct ?? 0) >= 0 ? 'pos' : 'neg'}`}>{fmt.pct(r.day_pct)}</td>
                  <td className="num">{fmt.px(r.or_high)}</td>
                  <td className="num">{fmt.px(r.plan?.entry)}</td>
                  <td className="num">{fmt.px(r.plan?.stop)}</td>
                  <td className="num">{fmt.px(r.plan?.target)}</td>
                  <td className="num">{r.rvol != null ? `${r.rvol.toFixed(2)}×` : '—'}</td>
                  <td className="small">{r.daily_setups.join(', ') || '—'}</td>
                </tr>
              )
            })}
            {!rows.length && <tr><td colSpan={10} className="muted empty">
              {data?.as_of ? 'Nothing here right now. No trade is a valid answer.' : 'Run a scan to see setups.'}</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  )
}
