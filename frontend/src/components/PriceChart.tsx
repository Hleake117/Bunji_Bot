import { useEffect, useRef } from 'react'
import {
  CandlestickSeries, ColorType, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time,
  type UTCTimestamp,
} from 'lightweight-charts'
import type { Bar } from '../api'

// lightweight-charts draws timestamps in UTC; shift them so the axis reads New York time.
const nyOffset = (ts: number) => {
  const d = new Date(ts * 1000)
  const ny = new Date(d.toLocaleString('en-US', { timeZone: 'America/New_York' }))
  const utc = new Date(d.toLocaleString('en-US', { timeZone: 'UTC' }))
  return (ny.getTime() - utc.getTime()) / 1000
}
const toNY = (ts: number) => (ts + nyOffset(ts)) as UTCTimestamp

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()

export type Level = { price: number; label: string; kind: 'range' | 'entry' | 'stop' | 'target' | 'position' }
/** A marker at a moment in time; it snaps to the bar that contains it. */
export type Mark = { time: number; kind: 'trigger' | 'buy' | 'sell-win' | 'sell-loss'; text: string }

type Parts = {
  chart: IChartApi
  candles: ISeriesApi<'Candlestick'>
  vol: ISeriesApi<'Histogram'>
  markers: ISeriesMarkersPluginApi<Time>
  lines: IPriceLine[]
}

export function PriceChart({ bars, levels = [], marks = [], daily = false, height = 380, fitKey = '', follow = false,
  label = '5-minute candlestick chart with the opening range, entry, stop and target levels' }: {
  bars: Bar[]; levels?: Level[]; marks?: Mark[]; daily?: boolean; height?: number
  /** Re-fit the view when this changes (new symbol or range). */ fitKey?: string
  /** Keep the newest bar in view on every update (practice replay). */ follow?: boolean
  label?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const parts = useRef<Parts | null>(null)
  const fitted = useRef<string | null>(null)

  useEffect(() => {
    if (!ref.current) return
    const chart = createChart(ref.current, {
      height,
      layout: { background: { type: ColorType.Solid, color: css('--surface') }, textColor: css('--text-2'),
        fontFamily: 'inherit', attributionLogo: false },
      grid: { vertLines: { color: css('--grid') }, horzLines: { color: css('--grid') } },
      rightPriceScale: { borderColor: css('--border') },
      timeScale: { borderColor: css('--border'), timeVisible: true, secondsVisible: false },
      crosshair: { mode: 0 },
      autoSize: true,
    })
    const up = css('--up'), down = css('--down')
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down,
    })
    const vol = chart.addSeries(HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false })
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    parts.current = { chart, candles, vol, markers: createSeriesMarkers(candles, []), lines: [] }
    fitted.current = null
    return () => { chart.remove(); parts.current = null }
  }, [height])

  useEffect(() => {
    const p = parts.current
    if (!p) return
    p.chart.applyOptions({ timeScale: { timeVisible: !daily } })
    p.candles.setData(bars.map(b => ({ time: toNY(b.time), open: b.o, high: b.h, low: b.l, close: b.c })))
    p.vol.setData(bars.map(b => ({ time: toNY(b.time), value: b.v, color: b.c >= b.o ? css('--up-soft') : css('--down-soft') })))
    if (follow || fitted.current !== fitKey) {
      p.chart.timeScale().fitContent()
      fitted.current = fitKey
    }
  }, [bars, daily, fitKey, follow])

  useEffect(() => {
    const p = parts.current
    if (!p) return
    for (const l of p.lines) p.candles.removePriceLine(l)
    const colors = { range: css('--text-3'), entry: css('--accent'), stop: css('--down'), target: css('--up'), position: css('--accent') }
    p.lines = levels.map(l => p.candles.createPriceLine({
      price: l.price, color: colors[l.kind], lineWidth: l.kind === 'range' ? 1 : 2,
      lineStyle: l.kind === 'range' ? LineStyle.Dashed : l.kind === 'position' ? LineStyle.Dotted : LineStyle.Solid,
      axisLabelVisible: true, title: l.label,
    }))
  }, [levels, bars])

  useEffect(() => {
    const p = parts.current
    if (!p) return
    const times = bars.map(b => b.time)
    const snap = (t: number) => {          // the bar that contains t (markers must sit on a bar)
      let lo = 0, hi = times.length - 1, ans = -1
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (times[mid] <= t) { ans = mid; lo = mid + 1 } else hi = mid - 1 }
      return ans < 0 ? null : times[ans]
    }
    const style = {
      trigger: { color: css('--accent'), position: 'belowBar', shape: 'arrowUp' },
      buy: { color: css('--accent'), position: 'belowBar', shape: 'arrowUp' },
      'sell-win': { color: css('--up'), position: 'aboveBar', shape: 'arrowDown' },
      'sell-loss': { color: css('--down'), position: 'aboveBar', shape: 'arrowDown' },
    } as const
    const out: SeriesMarker<Time>[] = []
    for (const m of marks) {
      const t = snap(m.time)
      if (t == null || (times.length && m.time > times[times.length - 1] + (daily ? 86400 : 900))) continue
      out.push({ time: toNY(t), text: m.text, ...style[m.kind] })
    }
    out.sort((a, b) => (a.time as number) - (b.time as number))
    p.markers.setMarkers(out)
  }, [marks, bars, daily])

  return <div ref={ref} className="chart" style={{ height }} role="img" aria-label={label} />
}

export function EquityChart({ points, start }: { points: { t: string; equity: number }[]; start: number }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!ref.current || !points.length) return
    const chart = createChart(ref.current, {
      height: 220, autoSize: true,
      layout: { background: { type: ColorType.Solid, color: css('--surface') }, textColor: css('--text-2'), fontFamily: 'inherit', attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: css('--grid') } },
      rightPriceScale: { borderColor: css('--border') },
      timeScale: { borderColor: css('--border'), timeVisible: true },
    })
    const line = chart.addSeries(LineSeries, { color: css('--accent'), lineWidth: 2, priceLineVisible: false })
    // one point per closed trade; nudge equal timestamps so the series stays strictly increasing
    let lastT = 0
    const data = points.map(p => {
      let t = Math.floor(new Date(p.t).getTime() / 1000)
      if (t <= lastT) t = lastT + 1
      lastT = t
      return { time: toNY(t), value: p.equity }
    })
    line.setData(data)
    line.createPriceLine({ price: start, color: css('--text-3'), lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: 'start' })
    chart.timeScale().fitContent()
    return () => chart.remove()
  }, [points, start])
  if (!points.length) return <p className="muted">The equity curve appears after the first closed paper trade.</p>
  return <div ref={ref} className="chart" style={{ height: 220 }} role="img" aria-label="Paper account equity after each closed trade" />
}
