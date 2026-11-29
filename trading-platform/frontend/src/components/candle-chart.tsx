"use client";
import {
  CandlestickSeries, ColorType, createChart, createSeriesMarkers, CrosshairMode, HistogramSeries, type IChartApi,
  type ISeriesApi, LineSeries, LineStyle, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";

export type CandleData = { time: number; open: number; high: number; low: number; close: number; volume: number };
export type Level = { price: number; label: string; kind: "support" | "resistance" | "entry" | "stop" | "target" };
export type Marker = { time: number; label: string; kind: "entry" | "exit" };

const css = (v: string) => (typeof window === "undefined" ? "#888" : getComputedStyle(document.documentElement).getPropertyValue(v).trim());

/** TradingView Lightweight Charts candlesticks + volume + overlays + levels + trade markers. */
export function CandleChart({ candles, overlays, levels = [], markers = [], showVolume = true, height = 460 }: {
  candles: CandleData[]; overlays?: Record<string, { time: number; value: number | null }[]>; levels?: Level[]; markers?: Marker[];
  showVolume?: boolean; height?: number;
}) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<{ c?: ISeriesApi<"Candlestick">; v?: ISeriesApi<"Histogram">; lines: ISeriesApi<"Line">[] }>({ lines: [] });

  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      height,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: css("--text-secondary"), fontFamily: "JetBrains Mono Variable, monospace", fontSize: 11 },
      grid: { vertLines: { color: css("--grid") }, horzLines: { color: css("--grid") } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: css("--border") },
      timeScale: { borderColor: css("--border"), timeVisible: true, secondsVisible: false },
      autoSize: true,
    });
    chart.current = c;
    series.current.c = c.addSeries(CandlestickSeries, {
      upColor: css("--good"), downColor: css("--critical"), borderVisible: false, wickUpColor: css("--good"), wickDownColor: css("--critical"),
    });
    if (showVolume) {
      series.current.v = c.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false });
      c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    }
    return () => { c.remove(); chart.current = null; series.current = { lines: [] }; };
  }, [height, showVolume]);

  useEffect(() => {
    const c = chart.current, s = series.current;
    if (!c || !s.c) return;
    s.c.setData(candles.map((k) => ({ time: k.time as UTCTimestamp, open: k.open, high: k.high, low: k.low, close: k.close })));
    s.v?.setData(candles.map((k) => ({ time: k.time as UTCTimestamp, value: k.volume,
      color: k.close >= k.open ? "rgba(10,172,35,0.35)" : "rgba(220,60,61,0.35)" })));
    s.lines.forEach((l) => c.removeSeries(l));
    s.lines = [];
    const palette: Record<string, [string, LineStyle, number]> = {
      ema20: [css("--series-1"), LineStyle.Solid, 2], ema50: [css("--series-2"), LineStyle.Solid, 2], ema200: [css("--series-3"), LineStyle.Solid, 2],
      bb_upper: ["rgba(154,168,184,0.45)", LineStyle.Dashed, 1], bb_mid: ["rgba(154,168,184,0.3)", LineStyle.Dotted, 1], bb_lower: ["rgba(154,168,184,0.45)", LineStyle.Dashed, 1],
    };
    Object.entries(overlays ?? {}).forEach(([k, pts]) => {
      const [color, style, width] = palette[k] ?? ["#888", LineStyle.Solid, 1];
      const l = c.addSeries(LineSeries, { color, lineStyle: style, lineWidth: width as 1 | 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      l.setData(pts.filter((p) => p.value !== null).map((p) => ({ time: p.time as UTCTimestamp, value: p.value as number })));
      s.lines.push(l);
    });
    const lc: Record<Level["kind"], string> = { support: "rgba(10,172,35,0.6)", resistance: "rgba(220,60,61,0.6)", entry: css("--series-1"), stop: css("--critical"), target: css("--good") };
    levels.forEach((lv) => s.c!.createPriceLine({ price: lv.price, color: lc[lv.kind], lineWidth: 1,
      lineStyle: lv.kind === "support" || lv.kind === "resistance" ? LineStyle.Dotted : LineStyle.Dashed, axisLabelVisible: true, title: lv.label }));
    if (markers.length) {
      const ms: SeriesMarker<Time>[] = markers.map((m) => ({ time: m.time as UTCTimestamp, position: m.kind === "entry" ? "belowBar" : "aboveBar",
        color: m.kind === "entry" ? css("--series-1") : css("--series-2"), shape: m.kind === "entry" ? "arrowUp" : "arrowDown", text: m.label }));
      createSeriesMarkers(s.c, ms.sort((a, b) => (a.time as number) - (b.time as number)));
    }
  }, [candles, overlays, levels, markers]);

  return <div ref={el} style={{ height }} className="w-full" dir="ltr" />;
}
