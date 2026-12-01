"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import "@/app/section-tabs.css";

export interface SectionTab {
  /** Absolute path of the tab's page. */
  href: string;
  label: string;
  /** Extra paths (prefixes) on which this tab stays active. */
  also?: readonly string[];
}

/** True when `pathname` is the tab's page or below it (or below one of its `also` paths). */
export function tabIsActive(pathname: string, tab: SectionTab): boolean {
  return [tab.href, ...(tab.also ?? [])].some(
    (path) => pathname === path || pathname.startsWith(`${path}/`),
  );
}

/**
 * The tab row of one channel (Facebook, Instagram): the same look as the WhatsApp tabs.
 * Plain links, so every tab keeps its own address and the old addresses keep working.
 */
export function SectionTabs({
  label,
  tabs,
  testId,
}: {
  label: string;
  tabs: readonly SectionTab[];
  testId: string;
}) {
  const pathname = usePathname() ?? "";
  return (
    <nav className="section-tabs" aria-label={label} data-testid={testId}>
      {tabs.map((tab) => {
        const active = tabIsActive(pathname, tab);
        return (
          <Link
            key={tab.href}
            href={tab.href}
            data-active={active ? "true" : "false"}
            aria-current={active ? "page" : undefined}
          >
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
