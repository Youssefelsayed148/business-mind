"use client";

import { useEffect, useRef, type RefObject } from "react";

/**
 * Makes a row of tabs or chips one swipeable line on phones: edge fades appear while there is
 * more to scroll to, and the active item is scrolled into view. Attach the returned ref to the
 * row and give it `className="swipe-row" data-scroll-ok`.
 */
export function useSwipeRow<T extends HTMLElement>(existing?: RefObject<T | null>) {
  const own = useRef<T>(null);
  const ref = existing ?? own;
  useEffect(() => {
    const row = ref.current;
    if (!row) return;
    const update = () => {
      const max = row.scrollWidth - row.clientWidth;
      const pos = Math.abs(row.scrollLeft); // negative in right-to-left rows
      row.dataset.fadeStart = String(pos > 1);
      row.dataset.fadeEnd = String(max - pos > 1);
    };
    const active = row.querySelector<HTMLElement>(
      '[aria-current="page"], [data-active="true"], [aria-selected="true"], [aria-pressed="true"]',
    );
    if (active && row.scrollWidth > row.clientWidth) {
      // Scroll the row only (not the page) so the active tab is visible.
      const a = active.getBoundingClientRect();
      const r = row.getBoundingClientRect();
      row.scrollLeft += a.left - r.left - (r.width - a.width) / 2;
    }
    update();
    row.addEventListener("scroll", update, { passive: true });
    const observer = new ResizeObserver(update);
    observer.observe(row);
    return () => {
      row.removeEventListener("scroll", update);
      observer.disconnect();
    };
  }, [ref]);
  return ref;
}
