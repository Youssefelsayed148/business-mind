"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ChevronRight, Menu, Search } from "lucide-react";
import { getAccessToken, getMe } from "@/lib/auth";
import type { User } from "@/lib/types";
import { Sidebar } from "./Sidebar";
import { CommandMenu } from "./CommandMenu";
import { PermissionProvider } from "@/lib/permissions";
import { breadcrumbsFor } from "@/lib/navigation";
import { OsirisMark } from "@/components/brand/OsirisMark";

const COLLAPSE_KEY = "many.sidebar.collapsed";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const [isMac, setIsMac] = useState(false);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      router.replace("/login");
      return;
    }
    getMe()
      .then(setUser)
      .finally(() => setReady(true));
  }, [router]);

  useEffect(() => setMenuOpen(false), [pathname]);

  // Remember the sidebar state per browser.
  useEffect(() => {
    try {
      setCollapsed(window.localStorage.getItem(COLLAPSE_KEY) === "1");
    } catch {
      /* storage unavailable: default to expanded */
    }
    setIsMac(/Mac|iPhone|iPad/.test(navigator.platform));
  }, []);

  const toggleCollapsed = useCallback(() => {
    setCollapsed((value) => {
      const next = !value;
      try {
        window.localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      return next;
    });
  }, []);

  // Ctrl/⌘ + B toggles the sidebar, Ctrl/⌘ + K opens the quick switcher.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey)) return;
      const key = event.key.toLowerCase();
      if (key === "b") {
        event.preventDefault();
        toggleCollapsed();
      } else if (key === "k") {
        event.preventDefault();
        setCommandOpen((value) => !value);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleCollapsed]);

  if (!ready) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-frame">
        <div className="flex flex-col items-center gap-4">
          <OsirisMark bot tone="brand" className="h-10 w-10" />
          <p className="text-sm font-medium text-muted">Loading workspace…</p>
        </div>
      </main>
    );
  }

  const crumbs = breadcrumbsFor(pathname);

  return (
    // Inset layout: off-white frame, light sidebar, and the page on a white panel with a hairline edge.
    <div className="flex h-screen min-h-0 max-w-[100vw] overflow-hidden bg-frame">
      <Sidebar userEmail={user?.email} open={menuOpen} onClose={() => setMenuOpen(false)} collapsed={collapsed} onToggleCollapsed={toggleCollapsed} />
      <PermissionProvider user={user}>
        <div className="flex h-screen min-w-0 flex-1 flex-col lg:py-1 lg:pr-1">
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white lg:rounded-xl lg:border lg:border-line">
            {/* Desktop top bar: breadcrumbs + quick switcher */}
            <header className="hidden h-12 shrink-0 items-center gap-4 border-b border-line px-5 lg:flex">
              <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px]">
                {crumbs.map((crumb, index) => (
                  <Fragment key={`${crumb.label}-${index}`}>
                    {index > 0 ? <ChevronRight className="h-3.5 w-3.5 shrink-0 text-subtle" aria-hidden="true" /> : null}
                    {crumb.href ? (
                      <Link href={crumb.href} className="truncate text-muted hover:text-ink">{crumb.label}</Link>
                    ) : (
                      <span className={`truncate ${index === crumbs.length - 1 ? "font-medium text-ink" : "text-muted"}`}>{crumb.label}</span>
                    )}
                  </Fragment>
                ))}
              </nav>
              <button
                type="button"
                onClick={() => setCommandOpen(true)}
                className="ml-auto flex h-8 w-[260px] items-center gap-2 rounded-lg border border-line bg-surface-2 px-2.5 text-[13px] text-subtle transition-colors hover:border-line-strong hover:text-muted"
              >
                <Search className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="flex-1 text-left">Jump to…</span>
                <kbd className="rounded border border-line bg-white px-1.5 text-[11px] text-muted">{isMac ? "⌘" : "Ctrl"} K</kbd>
              </button>
            </header>

            <main className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden">
              {/* Mobile top bar: sticky inside the scroller so content slides under the frosted glass. */}
              <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line/70 bg-white/70 px-4 backdrop-blur-xl backdrop-saturate-150 lg:hidden">
                <button type="button" onClick={() => setMenuOpen(true)} className="-ml-1.5 rounded-md p-1.5 text-ink hover:bg-ink/5" aria-label="Open menu">
                  <Menu className="h-5 w-5" />
                </button>
                <Link href="/overview" className="osiris-tile flex items-center gap-2">
                  <OsirisMark bot tone="brand" className="h-[22px] w-[22px]" />
                  <span className="text-[14px] font-semibold text-ink">Business Mind</span>
                </Link>
                <button type="button" onClick={() => setCommandOpen(true)} className="ml-auto rounded-md p-1.5 text-ink hover:bg-ink/5" aria-label="Search pages">
                  <Search className="h-[18px] w-[18px]" />
                </button>
              </header>
              <div className="mx-auto w-full min-w-0 max-w-[1440px] overflow-x-hidden px-4 py-6 md:px-8 md:py-7">{children}</div>
            </main>
          </div>
        </div>
        <CommandMenu open={commandOpen} onClose={() => setCommandOpen(false)} />
      </PermissionProvider>
    </div>
  );
}
