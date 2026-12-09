"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CornerDownLeft, Search } from "lucide-react";
import { navItems } from "@/lib/navigation";

/*
 * ⌘K / Ctrl+K quick switcher, the Linear / Vercel / Stripe pattern for jumping between pages.
 * Navigation only: it filters the app's real pages and opens the chosen one.
 */
export function CommandMenu({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return navItems;
    return navItems.filter((item) => `${item.label} ${item.section} ${item.keywords || ""}`.toLowerCase().includes(q));
  }, [query]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    const id = window.setTimeout(() => inputRef.current?.focus(), 10);
    return () => window.clearTimeout(id);
  }, [open]);

  useEffect(() => setActive(0), [query]);

  if (!open) return null;

  function go(href: string) {
    onClose();
    router.push(href);
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((i) => Math.min(i + 1, results.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter" && results[active]) {
      event.preventDefault();
      go(results[active].href);
    } else if (event.key === "Escape") {
      onClose();
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center px-4 pt-[14vh]" role="dialog" aria-modal="true" aria-label="Jump to page">
      <button type="button" aria-label="Close" className="absolute inset-0 bg-black/30 animate-fade-in" onClick={onClose} />
      <div className="relative w-full max-w-[560px] overflow-hidden rounded-xl border border-line bg-white shadow-pop animate-fade-in" onKeyDown={onKeyDown}>
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search className="h-4 w-4 text-subtle" aria-hidden="true" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Jump to a page…"
            className="h-12 flex-1 bg-transparent text-[14.5px] text-ink outline-none placeholder:text-subtle"
          />
          <kbd className="rounded border border-line px-1.5 py-0.5 text-[11px] text-muted">Esc</kbd>
        </div>
        <ul className="max-h-[340px] overflow-y-auto p-1.5" role="listbox">
          {results.length === 0 ? <li className="px-3 py-6 text-center text-[13px] text-muted">No pages match “{query}”.</li> : null}
          {results.map((item, index) => {
            const Icon = item.icon;
            const selected = index === active;
            return (
              <li key={item.href} role="option" aria-selected={selected}>
                <button
                  type="button"
                  onMouseEnter={() => setActive(index)}
                  onClick={() => go(item.href)}
                  className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-[13.5px] ${selected ? "bg-surface-3 text-ink" : "text-body"}`}
                >
                  <Icon className={`h-4 w-4 ${selected ? "text-brand-600" : "text-subtle"}`} />
                  <span className="flex-1">{item.label}</span>
                  <span className="text-[12px] text-subtle">{item.section}</span>
                  {selected ? <CornerDownLeft className="h-3.5 w-3.5 text-subtle" aria-hidden="true" /> : null}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
