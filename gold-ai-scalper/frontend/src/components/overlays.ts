import type { Marker, PriceLine, ZoneBox } from "./GoldChart";

const sec = (iso: string) => Math.floor(new Date(iso).getTime() / 1000);

export interface OverlayToggles { ob: boolean; fvg: boolean; liquidity: boolean; sr: boolean; sd: boolean; signals: boolean; news: boolean }

/** Build chart overlays from the backend analysis snapshot for one timeframe. */
export function analysisOverlays(analysis: any, tf: string, on: OverlayToggles) {
  const zones: ZoneBox[] = [];
  const lines: PriceLine[] = [];
  const a = analysis?.timeframes?.[tf] ?? analysis?.timeframes?.M5;
  if (!a) return { zones, lines };
  if (on.ob) for (const z of a.order_blocks ?? []) {
    const bull = z.direction === "bullish";
    zones.push({ top: z.top, bottom: z.bottom, from: sec(z.time), color: bull ? "rgba(34,197,94,0.14)" : "rgba(239,68,68,0.14)", label: `${z.kind === "order_block" ? "OB" : z.kind} ${a.timeframe}` });
  }
  if (on.fvg) for (const z of a.fvgs ?? []) {
    zones.push({ top: z.top, bottom: z.bottom, from: sec(z.time), color: z.direction === "bullish" ? "rgba(212,175,55,0.16)" : "rgba(168,85,247,0.15)", label: z.kind.toUpperCase() });
  }
  if (on.sd) for (const z of a.supply_demand ?? []) {
    zones.push({ top: z.top, bottom: z.bottom, from: sec(z.time), color: z.kind === "demand" ? "rgba(56,189,248,0.10)" : "rgba(251,146,60,0.10)", label: z.kind });
  }
  if (on.liquidity) for (const l of a.liquidity ?? []) {
    lines.push({ price: l.price, color: l.side === "buy_side" ? "#60a5fa" : "#f472b6", title: `${l.side === "buy_side" ? "BSL" : "SSL"} ${l.kind === "swing" ? "" : l.kind}`.trim(), dashed: true });
  }
  if (on.sr) for (const s of a.support_resistance ?? []) {
    lines.push({ price: s.price, color: "#8a8272", title: `${s.type === "support" ? "S" : "R"}×${s.touches}`, dashed: true });
  }
  const lv = analysis?.ict?.levels ?? {};
  if (on.liquidity) for (const k of ["pdh", "pdl", "pwh", "pwl"]) if (lv[k]) lines.push({ price: lv[k], color: "#a78bfa", title: k.toUpperCase(), dashed: true });
  return { zones, lines };
}

export function signalLines(s: any): PriceLine[] {
  if (!s) return [];
  return [
    { price: s.entry_zone[0], color: "#d4af37", title: "Entry", dashed: true },
    { price: s.entry_zone[1], color: "#d4af37", title: "", dashed: true },
    { price: s.stop_loss, color: "#ef4444", title: "SL" },
    { price: s.tp1, color: "#22c55e", title: "TP1" },
    { price: s.tp2, color: "#22c55e", title: "TP2" },
    { price: s.tp3, color: "#22c55e", title: "TP3" },
  ];
}

export function newsMarkers(events: any[]): Marker[] {
  return (events ?? [])
    .filter((e) => e.scheduled_at && (e.impact === "high" || e.impact === "medium"))
    .map((e) => ({ time: sec(e.scheduled_at), text: `${e.country} ${e.name}`.slice(0, 28), color: e.impact === "high" ? "#ef4444" : "#f59e0b" }));
}

export function signalMarkers(signals: any[]): Marker[] {
  return (signals ?? []).map((s) => ({
    time: sec(s.created_at), text: `${s.direction} ${s.score.toFixed(0)}`, color: s.direction === "BUY" ? "#22c55e" : "#ef4444",
    position: s.direction === "BUY" ? "belowBar" : "aboveBar",
  }));
}
