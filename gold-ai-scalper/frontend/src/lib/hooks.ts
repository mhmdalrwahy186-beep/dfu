import { useCallback, useEffect, useRef, useState } from "react";
import { api, currentToken, wsUrl } from "./api";

export function useApi<T>(path: string | null, intervalMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(path));
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      setData(d);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    setLoading(Boolean(path));
    load();
    if (!intervalMs) return;
    const id = setInterval(load, intervalMs);
    return () => clearInterval(id);
  }, [load, intervalMs, path]);
  return { data, error, loading, reload: load, setData };
}

export interface LiveTick {
  bid: number;
  ask: number;
  spread: number;
  mid: number;
  time: string;
  provider: string;
  data_class: string;
  quality?: { live_ok: boolean; data_class: string; reasons: string[]; tick_age_seconds: number | null; market_open: boolean };
}

type Listener = (type: string, data: any) => void;

/** One shared authenticated WebSocket with automatic reconnection. */
class LiveStream {
  ws: WebSocket | null = null;
  listeners = new Set<Listener>();
  retry = 1000;
  timer: number | null = null;
  ping: number | null = null;

  async connect() {
    if (this.ws && this.ws.readyState <= 1) return;
    const token = await currentToken();
    if (!token) return;
    const ws = new WebSocket(wsUrl());
    this.ws = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({ token }));
      this.retry = 1000;
      this.ping = window.setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000);
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        this.listeners.forEach((l) => l(msg.type, msg.data));
      } catch {
        /* ignore malformed */
      }
    };
    ws.onclose = () => {
      if (this.ping) clearInterval(this.ping);
      this.ws = null;
      if (this.listeners.size) this.timer = window.setTimeout(() => this.connect(), (this.retry = Math.min(this.retry * 2, 30000)));
    };
  }

  subscribe(l: Listener) {
    this.listeners.add(l);
    this.connect();
    return () => {
      this.listeners.delete(l);
      if (!this.listeners.size) {
        this.ws?.close();
        if (this.timer) clearTimeout(this.timer);
      }
    };
  }
}

export const live = new LiveStream();

export function useLive(types: string[], cb: Listener) {
  const ref = useRef(cb);
  ref.current = cb;
  const key = types.join(",");
  useEffect(() => live.subscribe((t, d) => key.split(",").includes(t) && ref.current(t, d)), [key]);
}

export function useLiveTick() {
  const [tick, setTick] = useState<LiveTick | null>(null);
  useLive(["tick"], (_t, d) => setTick(d));
  return tick;
}
