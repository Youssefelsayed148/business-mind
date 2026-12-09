"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LogOut, PanelLeftClose, PanelLeftOpen, X } from "lucide-react";
import { clearAccessToken } from "@/lib/auth";
import { navSections } from "@/lib/navigation";
import { OsirisMark } from "@/components/brand/OsirisMark";
import { ThemeToggle } from "./ThemeToggle";

function initials(email?: string) {
  if (!email) return "?";
  return email.slice(0, 2).toUpperCase();
}

/* Hover label for the collapsed rail. */
function RailTip({ label }: { label: string }) {
  return (
    <span className="pointer-events-none absolute left-full top-1/2 z-50 ml-3 -translate-y-1/2 whitespace-nowrap rounded-md bg-ink px-2 py-1 text-[12px] font-medium text-surface opacity-0 transition-opacity duration-100 group-hover:opacity-100">
      {label}
    </span>
  );
}

const iconButton = "inline-flex h-8 w-8 items-center justify-center rounded-md text-muted transition-colors hover:bg-ink/[0.05] hover:text-ink";

/*
 * Light sidebar on the app's off-white frame. It collapses to an icon rail with the
 * ChatGPT-style panel toggle (also Ctrl/Cmd + B). In the rail, hovering the logo turns it into
 * the "open sidebar" button, the same affordance ChatGPT uses.
 */
export function Sidebar({
  userEmail,
  open = false,
  onClose,
  collapsed = false,
  onToggleCollapsed,
}: {
  userEmail?: string;
  open?: boolean;
  onClose?: () => void;
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();

  const panel = (rail: boolean, mobile: boolean) => (
    <aside className={`flex h-full min-h-0 shrink-0 flex-col bg-frame text-ink transition-[width] duration-200 ease-out ${rail ? "w-[60px]" : "w-[224px]"}`}>
      {/* Header: logo + toggle */}
      <div className={`flex h-[56px] shrink-0 items-center ${rail ? "justify-center" : "justify-between gap-2 pl-4 pr-2.5"}`}>
        {rail ? (
          <button type="button" onClick={onToggleCollapsed} className="osiris-tile group relative inline-flex h-9 w-9 items-center justify-center rounded-md hover:bg-ink/[0.05]" aria-label="Open sidebar">
            <OsirisMark bot tone="brand" className="h-[22px] w-[22px] transition-opacity group-hover:opacity-0" />
            <PanelLeftOpen className="absolute h-[18px] w-[18px] text-ink opacity-0 transition-opacity group-hover:opacity-100" />
            <RailTip label="Open sidebar  ⌘B" />
          </button>
        ) : (
          <>
            <Link href="/overview" className="osiris-tile flex min-w-0 items-center gap-2.5" onClick={onClose}>
              <OsirisMark bot tone="brand" className="h-[22px] w-[22px] shrink-0" />
              <span className="truncate text-[14.5px] font-semibold text-ink">Business Mind</span>
            </Link>
            {mobile ? (
              <button type="button" onClick={onClose} className={iconButton} aria-label="Close menu">
                <X className="h-[18px] w-[18px]" />
              </button>
            ) : (
              <button type="button" onClick={onToggleCollapsed} className={`group relative ${iconButton}`} aria-label="Close sidebar" title="Close sidebar (Ctrl/⌘ + B)">
                <PanelLeftClose className="h-[18px] w-[18px]" />
              </button>
            )}
          </>
        )}
      </div>

      {/* The rail stays overflow-visible so hover labels are not clipped. */}
      <nav className={`grid min-h-0 flex-1 content-start pb-4 pt-2 ${rail ? "gap-3 overflow-visible px-2.5" : "gap-5 overflow-y-auto px-2.5"}`} aria-label="Main">
        {navSections.map((section, index) => (
          <div key={section.title} className="grid gap-0.5">
            {rail ? (
              index > 0 ? <div className="mx-2 mb-2 border-t border-line-strong/70" /> : null
            ) : (
              <p className="eyebrow px-2.5 pb-1 text-subtle">{section.title}</p>
            )}
            {section.items.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={onClose}
                  aria-current={active ? "page" : undefined}
                  aria-label={rail ? item.label : undefined}
                  className={`group relative flex h-8 items-center rounded-lg border text-[13.5px] transition-colors duration-100 ${rail ? "w-9 justify-center" : "gap-2.5 px-2.5"} ${
                    active ? "border-line bg-white font-medium text-ink" : "border-transparent text-body hover:bg-ink/[0.04] hover:text-ink"
                  }`}
                >
                  <Icon className={`h-4 w-4 shrink-0 ${active ? "text-brand-600" : "text-subtle group-hover:text-ink"}`} />
                  {rail ? <RailTip label={item.label} /> : <span className="truncate">{item.label}</span>}
                </Link>
              );
            })}
          </div>
        ))}
      </nav>

      <div className={`shrink-0 ${rail ? "flex flex-col items-center gap-1 pb-3" : "p-2.5"}`}>
        {rail ? (
          <>
            <ThemeToggle className={iconButton} />
            <span className="group relative inline-flex h-8 w-8 items-center justify-center rounded-full bg-brand-600 text-[10.5px] font-semibold text-white">
              {initials(userEmail)}
              <RailTip label={userEmail || "Signed in"} />
            </span>
            <button
              type="button"
              aria-label="Log out"
              className={`group relative ${iconButton}`}
              onClick={() => {
                clearAccessToken();
                router.push("/login");
              }}
            >
              <LogOut className="h-4 w-4" />
              <RailTip label="Log out" />
            </button>
          </>
        ) : (
          <div className="flex items-center gap-2.5 rounded-lg border border-line bg-white px-2.5 py-2">
            <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-600 text-[10.5px] font-semibold text-white">
              {initials(userEmail)}
            </span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12.5px] font-medium text-ink">{userEmail || "Signed in"}</p>
              <p className="text-[11px] text-muted">Admin</p>
            </div>
            {/* Grouped so the two icon actions sit together, apart from the account text. */}
            <div className="-mr-1 flex items-center">
              <ThemeToggle className="rounded-md p-1.5 text-muted transition-colors hover:bg-ink/5 hover:text-ink" />
              <button
                type="button"
                aria-label="Log out"
                title="Log out"
                className="rounded-md p-1.5 text-muted transition-colors hover:bg-ink/5 hover:text-ink"
                onClick={() => {
                  clearAccessToken();
                  router.push("/login");
                }}
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          </div>
        )}
      </div>
    </aside>
  );

  return (
    <>
      <div className="sticky top-0 hidden h-screen lg:flex">{panel(collapsed, false)}</div>
      {open ? (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-black/30 animate-fade-in" onClick={onClose} />
          <div className="relative h-full border-r border-line animate-slide-in">{panel(false, true)}</div>
        </div>
      ) : null}
    </>
  );
}
