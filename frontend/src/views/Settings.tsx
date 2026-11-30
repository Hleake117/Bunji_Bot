import { useEffect, useState } from 'react'
import { api, type Config } from '../api'

const FIELDS: { k: string; label: string; help: string; time?: boolean }[] = [
  { k: 'budget', label: 'Budget ($)', help: 'Account size the limits are based on' },
  { k: 'max_loss_per_trade_usd', label: 'Max loss per trade ($)', help: '1% of the account or less' },
  { k: 'max_daily_loss_usd', label: 'Daily loss limit ($)', help: 'Stop for the day when hit' },
  { k: 'max_trades_per_day', label: 'Max trades per day', help: '' },
  { k: 'min_reward_risk', label: 'Min reward:risk', help: 'Target at least this many R' },
  { k: 'target_r', label: 'ORB target (R)', help: 'Where the plan puts the target' },
  { k: 'max_position_pct', label: 'Max position (% of budget)', help: '' },
  { k: 'max_order_usd', label: 'Max order ($)', help: '' },
  { k: 'cash_buffer_pct', label: 'Cash buffer (%)', help: 'Always kept in cash' },
  { k: 'no_entries_before', label: 'No entries before (ET)', help: 'HH:MM', time: true },
  { k: 'no_entries_after', label: 'No entries after (ET)', help: 'HH:MM', time: true },
  { k: 'flat_by', label: 'Flat by (ET)', help: 'No overnight holds', time: true },
  { k: 'sim_half_spread', label: 'Sim: half spread ($/share)', help: 'Paid on each side of a paper fill' },
  { k: 'sim_slippage_bps', label: 'Sim: slippage (bps)', help: 'Extra on market and stop fills' },
  { k: 'sim_commission', label: 'Sim: commission ($/order)', help: '' },
]

export function Settings() {
  const [cfg, setCfg] = useState<Config | null>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [uni, setUni] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    api.config().then(c => { setCfg(c); setDraft(Object.fromEntries(FIELDS.map(f => [f.k, String(c[f.k] ?? '')]))) })
    api.universe().then(u => setUni(u.symbols.join(' ')))
  }, [])
  if (!cfg) return <div className="card muted">Loading…</div>

  const save = async () => {
    const changes: Config = {}
    for (const f of FIELDS) if (draft[f.k] !== String(cfg[f.k] ?? '')) changes[f.k] = f.time ? draft[f.k] : Number(draft[f.k])
    try {
      const loosened = ['max_loss_per_trade_usd', 'max_daily_loss_usd', 'max_trades_per_day'].filter(k => k in changes && Number(changes[k]) > Number(cfg[k]))
      if (loosened.length && !confirm(`You are loosening a risk rule (${loosened.join(', ')}). Your rules say never loosen them on impulse. Save anyway?`)) return
      const c = await api.saveConfig(changes)
      setCfg(c); setMsg({ ok: true, text: 'Saved to trader/config.json' })
    } catch (e) { setMsg({ ok: false, text: String((e as Error).message) }) }
  }
  const saveUni = async () => {
    const u = await api.saveUniverse(uni.split(/[\s,]+/).filter(Boolean))
    setUni(u.symbols.join(' ')); setMsg({ ok: true, text: `Universe saved: ${u.symbols.length} symbols` })
  }

  return (
    <section className="stack">
      <div className="card">
        <h3>Rules <span className="muted small">trader/config.json · shared with the day-trader skills</span></h3>
        <p className="muted small">Mode: <b>{cfg.paper ? 'paper' : 'LIVE'}</b>. This app only trades simulated money.</p>
        <div className="form-grid">
          {FIELDS.map(f => (
            <label key={f.k}>{f.label}
              <input value={draft[f.k] ?? ''} onChange={e => setDraft({ ...draft, [f.k]: e.target.value })}
                inputMode={f.time ? 'text' : 'decimal'} />
              {f.help && <span className="muted small">{f.help}</span>}
            </label>
          ))}
        </div>
        <button className="btn primary" onClick={save}>Save rules</button>
      </div>
      <div className="card">
        <h3>Scan universe</h3>
        <p className="muted small">The tickers Bunji scans. Liquid names with tight spreads work best for opening-range breakouts.</p>
        <textarea rows={6} value={uni} onChange={e => setUni(e.target.value)} aria-label="Scan universe" />
        <button className="btn" onClick={saveUni}>Save universe</button>
      </div>
      {msg && <p className={msg.ok ? 'pos' : 'error'}>{msg.text}</p>}
    </section>
  )
}
