import { useEffect, useRef } from 'react'
import {
  CandlestickSeries, ColorType, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type UTCTimestamp,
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

export type Level = { price: number; label: string; kind: 'range' | 'entry' | 'stop' | 'target' }

export function PriceChart({ bars, levels, triggerTime, height = 380 }:
  { bars: Bar[]; levels: Level[]; triggerTime?: number; height?: number }) {
  const ref = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)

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
    chartRef.current = chart
    const up = css('--up'), down = css('--down')
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down,
    })
    candles.setData(bars.map(b => ({ time: toNY(b.time), open: b.o, high: b.h, low: b.l, close: b.c })))
    const vol = chart.addSeries(HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false })
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } })
    vol.setData(bars.map(b => ({ time: toNY(b.time), value: b.v, color: b.c >= b.o ? css('--up-soft') : css('--down-soft') })))

    const colors = { range: css('--text-3'), entry: css('--accent'), stop: down, target: up }
    for (const l of levels) {
      candles.createPriceLine({
        price: l.price, color: colors[l.kind], lineWidth: l.kind === 'range' ? 1 : 2,
        lineStyle: l.kind === 'range' ? LineStyle.Dashed : LineStyle.Solid, axisLabelVisible: true, title: l.label,
      })
    }
    if (triggerTime) {
      createSeriesMarkers(candles, [{ time: toNY(triggerTime), position: 'belowBar', color: colors.entry, shape: 'arrowUp', text: 'trigger' }])
    }
    // keep a flat reference series so an empty day still renders an axis
    if (!bars.length) chart.addSeries(LineSeries, {}).setData([])
    chart.timeScale().fitContent()
    return () => { chart.remove(); chartRef.current = null }
  }, [bars, levels, triggerTime, height])

  return <div ref={ref} className="chart" style={{ height }} role="img"
    aria-label="5-minute candlestick chart with the opening range, entry, stop and target levels" />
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
