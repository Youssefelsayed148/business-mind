import type { ComponentType } from "react";
import {
  Activity,
  BotMessageSquare,
  Inbox,
  LayoutGrid,
  Megaphone,
  MessagesSquare,
  PanelsTopLeft,
  Plug,
  Users,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: ComponentType<{ className?: string }>; keywords?: string };
export type NavSection = { title: string; items: NavItem[] };

/* Single source for the sidebar, the breadcrumbs and the command menu. */
export const navSections: NavSection[] = [
  {
    title: "Workspace",
    items: [
      { href: "/overview", label: "Overview", icon: LayoutGrid, keywords: "home dashboard stats" },
      { href: "/accounts", label: "Accounts", icon: Plug, keywords: "connect instagram facebook whatsapp pages" },
    ],
  },
  {
    title: "Automation",
    items: [
      { href: "/campaigns", label: "Campaigns", icon: Megaphone, keywords: "instagram comment dm keywords" },
      { href: "/facebook-campaigns", label: "Facebook Campaigns", icon: PanelsTopLeft, keywords: "facebook pages comment" },
      { href: "/whatsapp", label: "WhatsApp", icon: MessagesSquare, keywords: "templates contacts outreach health" },
    ],
  },
  {
    title: "Audience",
    items: [
      { href: "/leads", label: "Leads", icon: Users, keywords: "contacts people" },
      { href: "/conversations", label: "Conversations", icon: BotMessageSquare, keywords: "ai chat handoff inbox" },
      { href: "/messages", label: "Messages", icon: Inbox, keywords: "sent failed delivery" },
    ],
  },
  {
    title: "System",
    items: [{ href: "/logs", label: "Logs", icon: Activity, keywords: "events activity audit" }],
  },
];

export const navItems = navSections.flatMap((section) => section.items.map((item) => ({ ...item, section: section.title })));

const segmentLabels: Record<string, string> = {
  new: "New",
  stats: "Stats",
  templates: "Templates",
  contacts: "Contacts",
  health: "Health",
  campaigns: "Campaigns",
};

/* "/campaigns/12/stats" -> [{Automation}, {Campaigns, /campaigns}, {#12, /campaigns/12}, {Stats}] */
export function breadcrumbsFor(pathname: string): Array<{ label: string; href?: string }> {
  const match = navItems
    .filter((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))
    .sort((a, b) => b.href.length - a.href.length)[0];
  if (!match) return [{ label: "Workspace" }];
  const crumbs: Array<{ label: string; href?: string }> = [{ label: match.section }, { label: match.label, href: match.href }];
  const rest = pathname.slice(match.href.length).split("/").filter(Boolean);
  let href = match.href;
  for (const segment of rest) {
    href += `/${segment}`;
    const label = segmentLabels[segment] || (/^\d+$/.test(segment) ? `#${segment}` : segment.replace(/[-_]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()));
    crumbs.push({ label, href });
  }
  delete crumbs[crumbs.length - 1].href;
  return crumbs;
}
