"use client";
import { useEffect, useRef } from "react";

/**
 * Animated trading scene drawn on a canvas: scrolling candlesticks, a glowing gold price line,
 * a perspective grid and drifting particles. Purely decorative: no prices, no numbers, no data.
 * Pauses when the tab is hidden and renders a single still frame for prefers-reduced-motion.
 */
export function MarketBackdrop({ intensity = "ambient" }: { intensity?: "ambient" | "hero" }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const hero = intensity === "hero";
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    let w = 0, h = 0, raf = 0, last = performance.now(), t = 0;

    // random-walk series reused for candles and the line (decorative only)
    let seed = 42;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    const walk: number[] = [];
    let v = 0.5, trend = 0;
    const extend = (n: number) => {
      for (let i = 0; i < n; i++) {
        trend += (rnd() - 0.5) * 0.004; trend *= 0.97;
        v += trend + (rnd() - 0.5) * 0.03 + (0.5 - v) * 0.004;
        walk.push(Math.max(0.12, Math.min(0.88, v)));
      }
    };
    extend(400);
    const particles = Array.from({ length: hero ? 70 : 35 }, () => ({ x: rnd(), y: rnd(), s: 0.4 + rnd() * 1.4, v: 0.01 + rnd() * 0.03 }));

    const resize = () => {
      w = canvas.clientWidth; h = canvas.clientHeight;
      canvas.width = Math.floor(w * dpr); canvas.height = Math.floor(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    const draw = () => {
      ctx.clearRect(0, 0, w, h);
      const a = hero ? 1 : 0.55;

      // perspective grid floor
      const horizon = h * 0.62;
      ctx.lineWidth = 1;
      for (let i = 0; i < 14; i++) {
        const p = ((i + (t * 0.25) % 1) / 14);
        const y = horizon + (h - horizon) * p * p;
        ctx.strokeStyle = `rgba(245,179,1,${0.16 * p * a})`;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
      }
      for (let i = -12; i <= 12; i++) {
        ctx.strokeStyle = `rgba(245,179,1,${0.08 * a})`;
        ctx.beginPath(); ctx.moveTo(w / 2 + i * 30, horizon); ctx.lineTo(w / 2 + i * w * 0.12, h); ctx.stroke();
      }

      // scrolling candlesticks
      const cw = w < 640 ? 9 : 16, gap = cw * 0.6, step = cw + gap;
      const offset = (t * 22) % step;
      const shift = Math.floor((t * 22) / step);
      while (walk.length < shift + Math.ceil(w / step) + 5) extend(200);
      const top = h * (hero ? 0.14 : 0.18), span = h * (hero ? 0.5 : 0.42);
      const vis = walk.slice(shift, shift + Math.ceil(w / step) + 4);
      const vmin = Math.min(...vis) - 0.02, vmax = Math.max(...vis) + 0.02;
      const norm = (x: number) => (x - vmin) / Math.max(0.05, vmax - vmin);
      for (let i = 0; i * step < w + step; i++) {
        const k = shift + i;
        const o = walk[k], c = walk[k + 1];
        const hi = norm(Math.max(o, c) + 0.006 + ((k * 7919) % 13) / 1500), lo = norm(Math.min(o, c) - 0.006 - ((k * 104729) % 11) / 1500);
        const x = w - (i * step - offset) - step;
        const up = c >= o;
        const col = up ? "10,172,35" : "220,60,61";
        const yO = top + (1 - norm(o)) * span, yC = top + (1 - norm(c)) * span;
        ctx.strokeStyle = `rgba(${col},${0.55 * a})`;
        ctx.beginPath(); ctx.moveTo(x + cw / 2, top + (1 - hi) * span); ctx.lineTo(x + cw / 2, top + (1 - lo) * span); ctx.stroke();
        ctx.fillStyle = `rgba(${col},${0.42 * a})`;
        ctx.fillRect(x, Math.min(yO, yC), cw, Math.max(2, Math.abs(yC - yO)));
      }

      // glowing gold price line with moving head
      ctx.save();
      ctx.shadowColor = "rgba(245,179,1,0.9)"; ctx.shadowBlur = hero ? 18 : 10;
      ctx.strokeStyle = `rgba(255,205,60,${0.75 * a})`; ctx.lineWidth = hero ? 2.4 : 1.6;
      ctx.beginPath();
      const pts = Math.ceil(w / step) + 2;
      let hx = 0, hy = 0;
      for (let i = 0; i < pts; i++) {
        const k = shift + i;
        const x = w - (i * step - offset) - step + cw / 2;
        const y = top + (1 - norm(walk[k + 1] * 0.7 + walk[k + 2] * 0.3)) * span;
        if (i === 0) { ctx.moveTo(x, y); hx = x; hy = y; } else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.lineTo(-step, top + span + 40); ctx.lineTo(w + step, top + span + 40); ctx.closePath();
      const grad = ctx.createLinearGradient(0, top, 0, top + span + 40);
      grad.addColorStop(0, `rgba(245,179,1,${0.16 * a})`); grad.addColorStop(1, "rgba(245,179,1,0)");
      ctx.fillStyle = grad; ctx.fill();
      ctx.shadowBlur = hero ? 18 : 10;
      ctx.fillStyle = "rgba(255,230,140,1)";
      ctx.beginPath(); ctx.arc(hx, hy, hero ? 4 : 3, 0, Math.PI * 2); ctx.fill();
      ctx.restore();

      // particles
      for (const p of particles) {
        p.y -= p.v * 0.016; if (p.y < 0) { p.y = 1; p.x = rnd(); }
        ctx.fillStyle = `rgba(255,215,94,${0.35 * a})`;
        ctx.beginPath(); ctx.arc(p.x * w, p.y * h, p.s, 0, Math.PI * 2); ctx.fill();
      }
    };

    const loop = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      if (!document.hidden) { t += dt; draw(); }
      raf = requestAnimationFrame(loop);
    };
    if (reduced) draw(); else raf = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", resize); };
  }, [intensity]);

  return (
    <canvas ref={ref} aria-hidden="true" dir="ltr"
      className={`pointer-events-none fixed inset-0 -z-10 h-full w-full ${intensity === "hero" ? "opacity-100" : "opacity-60"}`} />
  );
}
