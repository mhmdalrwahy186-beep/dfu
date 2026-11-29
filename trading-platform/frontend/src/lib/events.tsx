"use client";
import { createContext, useContext, useEffect, useRef, useState } from "react";

export type AegisEvent = { topic: string; ts?: string; data: any };
type Ctx = { connected: boolean; last: AegisEvent | null; subscribe: (fn: (e: AegisEvent) => void) => () => void; recent: AegisEvent[] };
const EventsCtx = createContext<Ctx | null>(null);

function wsUrl() {
  const env = process.env.NEXT_PUBLIC_WS_URL;
  if (env) return env;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  // Local install (dashboard on :3000, API on :8000): use the same host name, so it also works
  // from a phone on the same Wi-Fi. Behind the production reverse proxy everything is one origin.
  if (window.location.port === "3000") return `${proto}//${window.location.hostname}:8000/ws`;
  return `${proto}//${window.location.host}/ws`;
}

export function EventsProvider({ children }: { children: React.ReactNode }) {
  const [connected, setConnected] = useState(false);
  const [last, setLast] = useState<AegisEvent | null>(null);
  const [recent, setRecent] = useState<AegisEvent[]>([]);
  const subs = useRef(new Set<(e: AegisEvent) => void>());
  useEffect(() => {
    let ws: WebSocket | null = null;
    let stop = false;
    let backoff = 1000;
    const connect = () => {
      if (stop) return;
      ws = new WebSocket(wsUrl());
      ws.onopen = () => { setConnected(true); backoff = 1000; };
      ws.onclose = () => {
        setConnected(false);
        if (!stop) setTimeout(connect, Math.min(backoff *= 2, 30000));
      };
      ws.onmessage = (m) => {
        let e: AegisEvent;
        try { e = JSON.parse(m.data); } catch { return; }
        if (e.topic === "ping") return;
        if (e.topic === "hello") { setRecent((e.data?.recent ?? []).slice(-60)); return; }
        setLast(e);
        setRecent((r) => [...r.slice(-59), e]);
        subs.current.forEach((fn) => fn(e));
      };
    };
    connect();
    return () => { stop = true; ws?.close(); };
  }, []);
  const subscribe = (fn: (e: AegisEvent) => void) => { subs.current.add(fn); return () => { subs.current.delete(fn); }; };
  return <EventsCtx.Provider value={{ connected, last, subscribe, recent }}>{children}</EventsCtx.Provider>;
}

export function useEvents() {
  const c = useContext(EventsCtx);
  if (!c) throw new Error("EventsProvider missing");
  return c;
}

/** Re-run a callback whenever an event with one of the given topic prefixes arrives. */
export function useEventRefresh(prefixes: string[], fn: () => void) {
  const { subscribe } = useEvents();
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => subscribe((e) => { if (prefixes.some((p) => e.topic.startsWith(p))) ref.current(); }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [subscribe, prefixes.join("|")]);
}
