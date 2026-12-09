"use client";

import { useEffect, useRef } from "react";

/*
 * Slow, low-contrast ASCII field (the Osiris site's technique: a brightness field mapped to a
 * character ramp). Overlapping sine waves drift across the panel; each cell becomes a glyph by
 * brightness. Purely decorative: aria-hidden, no pointer events, ~12fps, paused when the tab is
 * hidden, and a single still frame for people who prefer reduced motion.
 */
const RAMP = " .·:-=+*";
const CELL_W = 7;
const CELL_H = 13;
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
      for (let y = 0; y < rows; y++) {
        let line = "";
        for (let x = 0; x < cols; x++) {
          const v =
            Math.sin(x * 0.085 + t * 0.55) +
            Math.sin(y * 0.12 - t * 0.38) +
            Math.sin((x + y) * 0.045 + t * 0.27) +
            Math.sin(Math.hypot(x - cols * 0.3 - Math.sin(t * 0.2) * 12, y - rows * 0.35) * 0.16 - t * 0.9);
          const n = (v + 4) / 8; // 0..1
          const shaped = Math.pow(n, 2.2);
          line += RAMP[Math.min(RAMP.length - 1, Math.floor(shaped * RAMP.length))];
        }
        lines.push(line);
      }
      pre.textContent = lines.join("\n");
    };

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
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
    <div ref={hostRef} aria-hidden="true" className={`pointer-events-none select-none overflow-hidden ${className}`}>
      <pre
        ref={preRef}
        className="m-0 whitespace-pre font-[ui-monospace,SFMono-Regular,Menlo,Consolas,monospace]"
        style={{ fontSize: 11, lineHeight: `${CELL_H}px`, letterSpacing: 0 }}
      />
    </div>
  );
}
