import { useEffect, useRef } from "react";
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type ISeriesApi, type ISeriesPrimitive, type IPrimitivePaneRenderer, type IPrimitivePaneView,
  type SeriesAttachedParameter, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";

export interface Bar { time: number; open: number; high: number; low: number; close: number; volume?: number }
export interface ZoneBox { top: number; bottom: number; from: number; color: string; label?: string }
export interface PriceLine { price: number; color: string; title: string; dashed?: boolean }
export interface Marker { time: number; text: string; color: string; position?: "aboveBar" | "belowBar" }

/** Draws order blocks / FVGs / liquidity zones as rectangles from their origin bar to the right edge. */
class ZonesPrimitive implements ISeriesPrimitive<Time> {
  zones: ZoneBox[] = [];
  private p: SeriesAttachedParameter<Time> | null = null;
  attached(param: SeriesAttachedParameter<Time>) { this.p = param; }
  detached() { this.p = null; }
  setZones(z: ZoneBox[]) { this.zones = z; this.p?.requestUpdate(); }
  paneViews(): readonly IPrimitivePaneView[] {
    const self = this;
    const renderer: IPrimitivePaneRenderer = {
      draw(target: any) {
        const p = self.p;
        if (!p) return;
        target.useBitmapCoordinateSpace((scope: any) => {
          const ctx: CanvasRenderingContext2D = scope.context;
          const hr = scope.horizontalPixelRatio, vr = scope.verticalPixelRatio;
          for (const z of self.zones) {
            const y1 = p.series.priceToCoordinate(z.top);
            const y2 = p.series.priceToCoordinate(z.bottom);
            let x1 = p.chart.timeScale().timeToCoordinate(z.from as UTCTimestamp);
            if (y1 === null || y2 === null) continue;
            if (x1 === null) x1 = 0 as any;
            const x = Math.round((x1 as number) * hr), w = scope.bitmapSize.width - x;
            const y = Math.round(Math.min(y1, y2) * vr), h = Math.max(1, Math.round(Math.abs(y2 - y1) * vr));
            ctx.fillStyle = z.color;
            ctx.fillRect(x, y, w, h);
            if (z.label) {
              ctx.fillStyle = "rgba(220,210,180,0.85)";
              ctx.font = `${10 * vr}px sans-serif`;
              ctx.fillText(z.label, x + 4 * hr, y + 11 * vr);
            }
          }
        });
      },
    };
    return [{ renderer: () => renderer, zOrder: () => "bottom" } as IPrimitivePaneView];
  }
}

export default function GoldChart({ bars, zones = [], lines = [], markers = [], height = 420, light = false }: {
  bars: Bar[]; zones?: ZoneBox[]; lines?: PriceLine[]; markers?: Marker[]; height?: number; light?: boolean;
}) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const vol = useRef<ISeriesApi<"Histogram"> | null>(null);
  const zonesPrim = useRef(new ZonesPrimitive());
  const markersApi = useRef<ReturnType<typeof createSeriesMarkers<Time>> | null>(null);
  const priceLines = useRef<any[]>([]);

  useEffect(() => {
    if (!el.current) return;
    const c = createChart(el.current, {
      height,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: light ? "#3b372e" : "#b9b4a6", fontSize: 11 },
      grid: { vertLines: { color: light ? "#eee9dc" : "#1d1d22" }, horzLines: { color: light ? "#eee9dc" : "#1d1d22" } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: light ? "#ddd6c4" : "#2a2a31" },
      timeScale: {
        borderColor: light ? "#ddd6c4" : "#2a2a31", timeVisible: true, secondsVisible: false,
        // axis labels in Oman time (data is UTC); type >= 3 = intraday tick
        tickMarkFormatter: (t: Time, type: number) => new Intl.DateTimeFormat("en-GB", type >= 3
          ? { timeZone: "Asia/Muscat", hour: "2-digit", minute: "2-digit", hour12: false }
          : { timeZone: "Asia/Muscat", day: "2-digit", month: "short" }).format(new Date((t as number) * 1000)),
      },
      localization: {
        timeFormatter: (t: number) => new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Muscat", hour: "2-digit", minute: "2-digit", day: "2-digit", month: "short" }).format(new Date(t * 1000)),
      },
      autoSize: true,
    });
    const s = c.addSeries(CandlestickSeries, {
      upColor: "#d4af37", downColor: "#6b6457", borderUpColor: "#d4af37", borderDownColor: "#8a8272",
      wickUpColor: "#d4af37", wickDownColor: "#8a8272", priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    const v = c.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, color: "rgba(212,175,55,0.25)" });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
    s.attachPrimitive(zonesPrim.current);
    markersApi.current = createSeriesMarkers(s, []);
    chart.current = c;
    series.current = s;
    vol.current = v;
    return () => {
      c.remove();
      chart.current = null;
      series.current = null;
    };
  }, [height, light]);

  useEffect(() => {
    if (!series.current) return;
    series.current.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
    vol.current?.setData(bars.map((b) => ({ time: b.time as UTCTimestamp, value: b.volume ?? 0 })));
  }, [bars]);

  useEffect(() => { zonesPrim.current.setZones(zones); }, [zones]);

  useEffect(() => {
    const s = series.current;
    if (!s) return;
    priceLines.current.forEach((pl) => s.removePriceLine(pl));
    priceLines.current = lines.map((l) => s.createPriceLine({
      price: l.price, color: l.color, lineWidth: 1, lineStyle: l.dashed ? LineStyle.Dashed : LineStyle.Solid, axisLabelVisible: true, title: l.title,
    }));
  }, [lines]);

  useEffect(() => {
    const valid = new Set(bars.map((b) => b.time));
    const ms: SeriesMarker<Time>[] = markers
      .map((m) => {
        // snap to the nearest bar at or before the event
        let t = m.time;
        if (!valid.has(t)) {
          const prev = bars.filter((b) => b.time <= t).pop();
          if (!prev) return null;
          t = prev.time;
        }
        return { time: t as UTCTimestamp, position: m.position ?? "aboveBar", color: m.color, shape: "circle", text: m.text } as SeriesMarker<Time>;
      })
      .filter((x): x is SeriesMarker<Time> => x !== null)
      .sort((a, b) => (a.time as number) - (b.time as number));
    markersApi.current?.setMarkers(ms);
  }, [markers, bars]);

  return <div ref={el} style={{ height }} className="w-full" dir="ltr" />;
}
