import { useEffect, useMemo, useRef, useState } from 'react'
import { api, fmt, type FeedItem } from '../api'

type Filter = 'all' | 'signal' | 'trades' | 'skip'
const FILTERS: [Filter, string][] = [['all', 'All'], ['signal', 'Signals'], ['trades', 'Trades'], ['skip', 'Skipped']]

const nyDay = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'America/New_York' })

function ago(iso: string, now: number) {
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

function Icon({ kind, tone }: { kind: FeedItem['kind']; tone: string }) {
  const path = {
    signal: 'M3 13l4-4 3 3 6-6M12 6h4v4',          // breakout arrow
    entry: 'M10 4v12M4 10h12',                      // plus: position opened
    exit: 'M4 10h12M11 5l5 5-5 5',                  // arrow out
    skip: 'M5 5l10 10M15 5L5 15',                   // cross
    expire: 'M10 5v5l3 2M10 2a8 8 0 100 16 8 8 0 000-16', // clock
  }[kind]
  return (
    <span className={`feed-icon ${tone}`} aria-hidden>
      <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2"
        strokeLinecap="round" strokeLinejoin="round"><path d={path} /></svg>
    </span>
  )
}

function describe(it: FeedItem): { tone: string; title: string; facts: [string, string][]; tag?: string } {
  switch (it.kind) {
    case 'signal': {
      const p = it.plan
      return {
        tone: 'sig', title: 'Broke out of its opening range', tag: it.setup,
        facts: [['Trigger', `${fmt.px(it.trigger_price)} at ${it.trigger_time}`], ['Stop', fmt.px(p.stop)],
          ['Target', fmt.px(p.target)], ['Rel. volume', it.rvol != null ? `${it.rvol.toFixed(1)}×` : '—']],
      }
    }
    case 'entry':
      return {
        tone: 'buy', title: `${it.source === 'auto' ? 'Auto-trader bought' : 'You bought'} ${it.qty} @ ${fmt.px(it.price)}`,
        tag: 'PAPER',
        facts: [['Stop', fmt.px(it.stop)], ['Target', fmt.px(it.target)], ['Risk', fmt.usd(it.risk_usd)],
          ['Odds to target', it.target_first != null ? `${Math.round(it.target_first)}%` : '—']],
      }
    case 'exit': {
      const win = (it.r ?? it.pnl) > 0
      const what = it.reason.startsWith('target') ? 'Hit target' : it.reason.startsWith('stop') ? 'Stopped out'
        : it.reason === 'flat by close' ? 'Closed flat by 15:55' : 'Closed'
      return {
        tone: win ? 'win' : 'loss', title: `${what}: ${fmt.r(it.r)} · ${fmt.usd(it.pnl)}`, tag: 'PAPER',
        facts: [['Sold', `${it.qty} @ ${fmt.px(it.price)}`], ['Bought', fmt.px(it.entry)],
          ['Held', heldFor(it.entry_time, it.at)]],
      }
    }
    case 'skip':
      return { tone: 'skip', title: 'Auto-trader passed', facts: [['Why', it.reason],
        ...(it.net_r != null ? [['Edge after costs', fmt.r(it.net_r)] as [string, string]] : [])] }
    case 'expire':
      return { tone: 'muted', title: `Limit order for ${it.qty} never filled`, facts: [['Limit', fmt.px(it.limit)]] }
  }
}

function heldFor(a: string, b: string) {
  const m = Math.round((new Date(b).getTime() - new Date(a).getTime()) / 60000)
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)}h ${m % 60}m`
}

export function Feed({ onOpen }: { onOpen: (s: string) => void }) {
  const [items, setItems] = useState<FeedItem[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [now, setNow] = useState(Date.now())
  const [fresh, setFresh] = useState<Set<number>>(new Set())
  const latest = useRef(0)

  useEffect(() => {
    let alive = true
    const load = async () => {
      try {
        const { items: got } = await api.feed(latest.current)
        if (!alive) return
        setErr(null)
        if (latest.current === 0) setItems(got)
        else if (got.length) {
          // newest event time first; a late-recorded signal slots in where it happened
          setItems(prev => [...got, ...(prev ?? [])].sort((a, b) => b.at.localeCompare(a.at) || b.id - a.id))
          setFresh(new Set(got.map(g => g.id)))
          setTimeout(() => alive && setFresh(new Set()), 6000)
        }
        if (got.length) latest.current = Math.max(latest.current, ...got.map(g => g.id))
        else if (latest.current === 0) setItems(i => i ?? [])
      } catch (e) { if (alive) setErr((e as Error).message) }
    }
    load()
    const id = setInterval(load, 10_000)
    const clockId = setInterval(() => setNow(Date.now()), 30_000)
    return () => { alive = false; clearInterval(id); clearInterval(clockId) }
  }, [])

  const today = nyDay(new Date().toISOString())
  const summary = useMemo(() => {
    const t = (items ?? []).filter(i => nyDay(i.at) === today)
    const exits = t.filter(i => i.kind === 'exit') as Extract<FeedItem, { kind: 'exit' }>[]
    return {
      signals: t.filter(i => i.kind === 'signal').length,
      entries: t.filter(i => i.kind === 'entry').length,
      wins: exits.filter(e => (e.r ?? e.pnl) > 0).length,
      losses: exits.filter(e => (e.r ?? e.pnl) <= 0).length,
      r: exits.reduce((s, e) => s + (e.r ?? 0), 0),
      usd: exits.reduce((s, e) => s + e.pnl, 0),
      closed: exits.length,
    }
  }, [items, today])

  const shown = (items ?? []).filter(i => filter === 'all' || (filter === 'trades' ? i.kind === 'entry' || i.kind === 'exit'
    : filter === 'skip' ? i.kind === 'skip' || i.kind === 'expire' : i.kind === filter))
  const groups: [string, FeedItem[]][] = []
  for (const it of shown) {
    const d = nyDay(it.at)
    if (!groups.length || groups[groups.length - 1][0] !== d) groups.push([d, []])
    groups[groups.length - 1][1].push(it)
  }
  const dayLabel = (d: string) => d === today ? 'Today'
    : new Date(`${d}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })

  return (
    <div className="feed">
      <section className="feed-summary" aria-label="Today so far">
        <div><b>{summary.signals}</b><span>signals</span></div>
        <div><b>{summary.entries}</b><span>paper trades</span></div>
        <div><b>{summary.wins}–{summary.losses}</b><span>won–lost</span></div>
        <div><b className={summary.r > 0 ? 'pos' : summary.r < 0 ? 'neg' : ''}>{summary.closed ? fmt.r(summary.r) : '—'}</b>
          <span>{summary.closed ? fmt.usd(summary.usd) : 'today'}</span></div>
      </section>

      <div className="chips" role="tablist" aria-label="Filter the feed">
        {FILTERS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? 'on' : ''}
            onClick={() => setFilter(k)}>{label}</button>
        ))}
        <span className="spacer" />
        <span className="muted small"><span className="dot live" /> live</span>
      </div>

      {err && <p className="error small">Feed unavailable: {err}</p>}
      {items === null && !err && <p className="muted empty">Loading…</p>}
      {items !== null && shown.length === 0 && (
        <div className="card empty muted">
          Nothing here yet. Signals appear once the opening range is set (after 9:45 ET) and a stock closes a
          5-minute bar above it; paper entries and exits follow.
        </div>
      )}

      {groups.map(([d, list]) => (
        <section key={d} aria-label={dayLabel(d)}>
          <h3 className="feed-day">{dayLabel(d)}</h3>
          <ul className="feed-list">
            {list.map(it => {
              const v = describe(it)
              return (
                <li key={it.id}>
                  <button className={`feed-card ${fresh.has(it.id) ? 'fresh' : ''}`}
                    onClick={() => it.symbol && onOpen(it.symbol)} disabled={!it.symbol}>
                    <Icon kind={it.kind} tone={v.tone} />
                    <div className="feed-body">
                      <div className="feed-head">
                        <span className="feed-sym">{it.symbol}</span>
                        {v.tag && <span className="tag">{v.tag}</span>}
                        <span className="spacer" />
                        <time className="muted small" dateTime={it.at} title={fmt.dt(it.at) + ' ET'}>
                          {fmt.time(it.at)} · {ago(it.at, now)}
                        </time>
                      </div>
                      <div className={`feed-title ${v.tone}`}>{v.title}</div>
                      <dl className="feed-facts">
                        {v.facts.map(([k, val]) => <div key={k}><dt>{k}</dt><dd>{val}</dd></div>)}
                      </dl>
                    </div>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
    </div>
  )
}
