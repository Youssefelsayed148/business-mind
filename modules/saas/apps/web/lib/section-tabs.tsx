"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { ChannelIcon } from "@/lib/channel-icon";
import { useSwipeRow } from "@/lib/swipe-row";

import "@/app/section-tabs.css";

export interface SectionTab {
  /** Absolute path of the tab's page. */
  href: string;
  label: string;
  /** Extra paths (prefixes) on which this tab stays active. */
  also?: readonly string[];
  /** Active only on its own page, not below it (a section's index tab). */
  exact?: boolean;
}

/** True when `pathname` is the tab's page or below it (or below one of its `also` paths). */
export function tabIsActive(pathname: string, tab: SectionTab): boolean {
  if (tab.exact) return pathname === tab.href;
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
  channel,
}: {
  label: string;
  tabs: readonly SectionTab[];
  testId: string;
  /** Channel identity shown before the tabs, e.g. { key: "instagram", name: "Instagram" }. */
  channel?: { key: string; name: string };
}) {
  const pathname = usePathname() ?? "";
  const row = useSwipeRow<HTMLElement>();
  return (
    <div className="channel-tabbar">
      {channel && <ChannelBadge channel={channel.key} name={channel.name} />}
      <nav
        ref={row}
        className="section-tabs swipe-row"
        data-scroll-ok
        aria-label={label}
        data-testid={testId}
      >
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
    </div>
  );
}

/** Channel identity chip (brand icon tile and name) used above a channel's tab row. */
export function ChannelBadge({
  channel,
  name,
}: {
  channel: string;
  name: string;
}) {
  return (
    <span className="channel-badge" data-channel={channel}>
      <span className="channel-badge-icon" aria-hidden="true">
        <ChannelIcon channel={channel} size={16} />
      </span>
      {name}
    </span>
  );
}
