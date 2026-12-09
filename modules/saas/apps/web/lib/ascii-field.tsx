"use client";

import { useEffect, useRef } from "react";

/*
 * Dense, faint ASCII field for the login panel (same technique as ManyOsirisChat's panel:
 * drifting sine waves mapped to a character ramp). Tighter cells and a slower, rippling
 * pattern so it reads as texture, not content. Decorative only: aria-hidden, ~12fps,
 * paused while the tab is hidden, one still frame for prefers-reduced-motion.
 */
const RAMP = " .,:;=+*#";
const CELL_W = 6;
const CELL_H = 10;
const FPS = 12;

export function AsciiField({ className = "" }: { className?: string }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const preRef = useRef<HTMLPreElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    const pre = preRef.current;
    if (!host || !pre) return;

    let cols = 0;
    let rows = 0;
    const measure = () => {
      cols = Math.ceil(host.clientWidth / CELL_W) + 1;
      rows = Math.ceil(host.clientHeight / CELL_H) + 1;
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);

    const draw = (t: number) => {
      const lines: string[] = [];
      const cx = cols * 0.5;
      const cy = rows * 0.4;
      for (let y = 0; y < rows; y++) {
        let line = "";
        for (let x = 0; x < cols; x++) {
          const d = Math.hypot((x - cx) * 0.6, y - cy);
          const v =
            Math.sin(d * 0.22 - t * 1.1) +
            Math.sin(x * 0.07 + t * 0.4) +
            Math.sin(y * 0.1 - t * 0.3) +
            Math.sin((x - y) * 0.05 + t * 0.25);
          const n = Math.pow((v + 4) / 8, 1.8);
          line += RAMP[Math.min(RAMP.length - 1, Math.floor(n * RAMP.length))];
        }
        lines.push(line);
      }
      pre.textContent = lines.join("\n");
    };

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      draw(0);
      return () => observer.disconnect();
    }

    let raf = 0;
    let last = 0;
    const start = performance.now();
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      if (document.hidden || now - last < 1000 / FPS) return;
      last = now;
      draw((now - start) / 1000);
    };
    raf = requestAnimationFrame(loop);

    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
    };
  }, []);

  return (
    <div
      ref={hostRef}
      aria-hidden="true"
      className={`ascii-field ${className}`}
    >
      <pre ref={preRef} />
    </div>
  );
}
