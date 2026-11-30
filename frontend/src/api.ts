// Typed client for the Bunji backend (/api, proxied to :8000 in dev).

export type Plan = { entry: number; stop: number; target: number; risk_per_share: number; target_r: number }
export type Trigger = { time: string; bar_index: number; price: number; vol_x_range: number | null }

export type SignalRow = {
  symbol: string
  status: 'triggered' | 'waiting' | 'forming' | 'expired' | 'too_tight' | 'no_data' | 'closed' | 'pre'
  last: number | null
  prev_close: number | null
  day_pct?: number
  or_high: number | null
  or_low: number | null
  trigger: Trigger | null
  plan: Plan | null
  r_now?: number
  minutes_since_trigger?: number
  distance_pct?: number
  rvol?: number | null
  dollar_volume?: number
  daily_setups: string[]
  rsi: number | null
}

export type Session = {
  date: string; trading_day: boolean; early_close: boolean; open: string; close: string
  no_entries_before: string; no_entries_after: string; flat_by: string
}

export type Signals = { as_of: string | null; rows: SignalRow[]; scanned: number; failed: number; session?: Session }

export type Status = {
  market: { now: string; state: 'pre' | 'open' | 'post' | 'closed'; date: string; early_close: boolean; close: string }
  session: Session
  last_scan: string | null
  scanning: boolean
  auto: boolean
}

export type Bar = { time: number; o: number; h: number; l: number; c: number; v: number }

export type SymbolView = SignalRow & { name: string; date: string; bars: Bar[]; session: Session }

export type Odds = {
  plan: { entry: number; stop: number; target: number }
  entry_bar: number
  replays: number; seed: number; sessions: number
  target_first: number; stop_first: number; neither: number; green: number
  avg_r: number; cost_r: number; net_r: number
  close_median: number; close_p5: number; close_p95: number; until: string
  history: { fired: number; target: number; stop: number; neither: number; avg_r: number | null }
  verdict: string
}

export type Trend = { symbol: string; name?: string; last: number; day_pct: number; vs_ma20_pct: number;
  vs_ma50_pct: number; five_day_pct: number | null; vwap?: number; above_vwap?: boolean }
export type Market = { as_of: string; regime: string; indexes: Trend[]; sectors: Trend[]; notes: string[] }

export type RiskCheck = { ok: boolean; reasons: string[]; warnings: string[] }
export type Preview = {
  symbol: string; type: string; last: number; entry: number; stop: number; target: number; qty: number
  max_loss: number; reward_risk: number | null; risk: RiskCheck
  sizing: { shares: number; binding: string; limits: Record<string, number> }
}

export type Trade = {
  id: number; symbol: string; qty: number; entry_time: string; entry_price: number; stop: number; target: number
  risk_per_share: number; exit_time: string | null; exit_price: number | null; exit_reason: string | null
  pnl: number | null; r_multiple: number | null; status: string; source: string; setup: string | null
  odds: Odds | null; last?: number; unrealized?: number; r_now?: number | null
}
export type Order = { id: number; symbol: string; qty: number; type: string; limit_price: number | null;
  stop: number; target: number; status: string; created_at: string; source: string }
export type Stats = {
  trades: number; win_rate?: number; avg_win_r?: number | null; avg_loss_r?: number | null
  expectancy_r?: number | null; profit_factor?: number | null; net_pnl?: number; max_drawdown?: number
  equity_curve?: { t: string; equity: number }[]; exits?: Record<string, number>
  calibration?: { trades: number; predicted_target_pct: number; actual_target_pct: number
    predicted_avg_r: number; actual_avg_r: number } | null
}
export type PaperState = {
  account: { starting_cash: number; cash: number; equity: number; pnl_total: number; created_at: string
    auto_enabled: number; auto_require_edge: number }
  open: Trade[]; pending: Order[]; closed: Trade[]; events: { id: number; at: string; kind: string; message: string }[]
  stats: Stats; today: { entries: number; risk_used: number }
}

export type Config = Record<string, number | string | boolean | string[]>

type FeedBase = { id: number; at: string; symbol: string | null }
export type FeedItem =
  | FeedBase & { kind: 'signal'; setup: string; trigger_time: string; trigger_price: number; vol_x_range: number | null
      or_high: number | null; or_low: number | null; plan: Plan; rvol: number | null; day_pct: number | null; daily_setups: string[] }
  | FeedBase & { kind: 'entry'; qty: number; price: number; stop: number; target: number; source: string
      setup: string | null; risk_usd: number; target_first: number | null; net_r: number | null }
  | FeedBase & { kind: 'exit'; qty: number; entry: number; price: number; reason: string; pnl: number
      r: number | null; source: string; setup: string | null; entry_time: string }
  | FeedBase & { kind: 'skip'; reason: string; net_r: number | null; source: string }
  | FeedBase & { kind: 'expire'; qty: number; limit: number | null; source: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!r.ok) {
    let msg = `${r.status}`
    try { msg = (await r.json()).detail ?? msg } catch { /* not json */ }
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  return r.json() as Promise<T>
}

const body = (b: unknown) => ({ method: 'POST', body: JSON.stringify(b) })

export const api = {
  status: () => req<Status>('/api/status'),
  market: () => req<Market>('/api/market'),
  signals: () => req<Signals>('/api/signals'),
  scan: () => req<Signals>('/api/scan', { method: 'POST' }),
  symbol: (s: string) => req<SymbolView>(`/api/symbol/${encodeURIComponent(s)}`),
  odds: (s: string, p?: { entry: number; stop: number; target: number }) =>
    req<Odds>(`/api/symbol/${encodeURIComponent(s)}/odds` + (p ? `?entry=${p.entry}&stop=${p.stop}&target=${p.target}` : '')),
  config: () => req<Config>('/api/config'),
  saveConfig: (c: Config) => req<Config>('/api/config', { method: 'PUT', body: JSON.stringify(c) }),
  universe: () => req<{ symbols: string[] }>('/api/universe'),
  saveUniverse: (symbols: string[]) => req<{ symbols: string[] }>('/api/universe', { method: 'PUT', body: JSON.stringify({ symbols }) }),
  paper: () => req<PaperState>('/api/paper'),
  feed: (after = 0) => req<{ items: FeedItem[] }>(`/api/feed?after=${after}&limit=200`),
  preview: (o: OrderIn) => req<Preview>('/api/paper/preview', body(o)),
  order: (o: OrderIn) => req<{ ok: boolean; order_id?: number; preview: Preview }>('/api/paper/orders', body(o)),
  cancel: (id: number) => req<{ ok: boolean }>(`/api/paper/orders/${id}/cancel`, { method: 'POST' }),
  close: (id: number) => req<{ ok: boolean }>(`/api/paper/trades/${id}/close`, { method: 'POST' }),
  auto: (enabled: boolean, require_edge: boolean) =>
    req('/api/paper/auto', { method: 'PUT', body: JSON.stringify({ enabled, require_edge }) }),
  reset: (starting_cash?: number) => req('/api/paper/reset', body({ starting_cash })),
}

export type OrderIn = { symbol: string; stop: number; target: number; type: 'market' | 'limit'
  limit_price?: number; qty?: number; setup?: string }

export const fmt = {
  px: (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })),
  usd: (n: number | null | undefined) => (n == null ? '—' : (n < 0 ? '-$' : '$') + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })),
  pct: (n: number | null | undefined) => (n == null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}%`),
  r: (n: number | null | undefined) => (n == null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}R`),
  time: (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleTimeString('en-US', { timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit' }) : '—'),
  dt: (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '—'),
}
