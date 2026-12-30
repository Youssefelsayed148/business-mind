"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import * as api from "./api";
import { roleSatisfies, useSession } from "./session";
import { Icon } from "./icons";
import { ThemeToggle } from "./theme";
import { BotMark } from "./bot-mark";
import { WorkspaceSwitcher } from "./workspace-switcher";
import { ChannelIcon } from "./channel-icon";
import { visibleMenu, type MenuEntry } from "./menu";
import { ORG_ROLE_LABEL } from "./org-role";
import { pageLabel } from "./page-title";
import { useOrgRole } from "./use-org-role";
import { VerifyBanner } from "./verify-banner";
import { useEntitlements } from "./billing";
import { useMetaNative } from "./meta/hooks";
import { BillingBanner } from "./billing-ui";
import { useCapabilities } from "./capabilities";
import { ASSISTANT_TOGGLE } from "./assistant-launcher";
import { useAgentAvailable } from "./agent-state";

/** Icon for a Business Mind channel menu entry (menu.ts is data only). */
function menuSymbol(entry: MenuEntry) {
  switch (entry.label) {
    case "WhatsApp":
      return <ChannelIcon channel="whatsapp" size={18} />;
    case "Facebook":
      return <ChannelIcon channel="messenger" size={18} />;
    case "Instagram":
      return <ChannelIcon channel="instagram" size={18} />;
    case "Channels overview":
      return <Icon name="operations" />;
    case "Leads":
      return <Icon name="contacts" />;
    case "Messages":
      return <Icon name="messages" />;
    case "Logs":
      return <Icon name="file-text" />;
    case "Automations":
      return <Icon name="sparkle" />;
    default:
      return <Icon name="conversations" />;
  }
}

const SHORTCUTS = "Shortcuts";

type Destination = {
  label: string;
  href: string;
  symbol: React.ReactNode;
  /** Extra paths that keep this item active (the Conversations module spans several routes). */
  also?: (pathname: string) => boolean;
  /** Paths owned by another item, so this one is not active there. */
  except?: (pathname: string) => boolean;
  /** Command-palette entry only: not shown in the sidebar. */
  paletteOnly?: boolean;
  /** Sidebar section override (Business Mind channel pages). */
  group?: string;
};
export function AppShell({
  tenantId,
  platform = false,
  children,
}: {
  tenantId?: string;
  platform?: boolean;
  children: ReactNode;
}) {
  const { me, refresh, roleIn, staffOrganizations, staffOrganizationsError } =
    useSession();
  const pathname = usePathname();
  const router = useRouter();
  const [collapsed, setCollapsed] = useState(false);
  const [assistantOn, setAssistantOn] = useState(false);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(0);
  const palette = useRef<HTMLDialogElement>(null);
  const drawer = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const membership = me?.memberships?.find((m) => m.tenant_id === tenantId);
  const organizations = me?.is_platform_staff
    ? (staffOrganizations ?? []).map((org) => ({
        tenant_id: org.id,
        tenant_name: org.name,
      }))
    : (me?.memberships ?? []);
  const organizationName =
    organizations.find((org) => org.tenant_id === tenantId)?.tenant_name ??
    membership?.tenant_name;
  const role = tenantId ? roleIn(tenantId) : null;
  const { role: orgRole } = useOrgRole(tenantId);
  // D5c: native-only channel entries (Instagram) appear once the API says the engine is on.
  const metaNative = useMetaNative().enabled;
  // W2: client Owners and Admins see Bots when the API says they manage them.
  const { caps } = useCapabilities(platform ? undefined : tenantId);
  // Phase B4: lock states only while the API reports enforcement on (off = 404 = null).
  const { status: billing } = useEntitlements(platform ? undefined : tenantId);
  const base = `/app/${tenantId}`;
  // v2 agent: the entry appears only when GET /agent/{tenant}/settings answers 200 (off = 404).
  const agentOn = useAgentAvailable(platform ? undefined : tenantId);
  // The Assistant entry appears only when the API says it is on for this person (off = 404).
  useEffect(() => {
    if (platform || !tenantId) return;
    let live = true;
    api
      .assistantEnabled(tenantId)
      .then((on) => live && setAssistantOn(on))
      .catch(() => live && setAssistantOn(false));
    return () => {
      live = false;
    };
  }, [platform, tenantId]);
  // Inbox, History and the per-bot saved threads are one module.
  const inConversations = (path: string) =>
    path.startsWith(`${base}/inbox`) ||
    path.startsWith(`${base}/conversations`) ||
    /\/bots\/[^/]+\/conversations(\/|$)/.test(path);
  const links: Destination[] = platform
    ? [
        // W7: supervise first; day-to-day client work is now the client's own.
        {
          label: "Organizations",
          href: "/platform",
          symbol: <Icon name="organization" />,
          group: "Supervise",
        },
        {
          label: "Operations",
          href: "/platform/operations",
          symbol: <Icon name="operations" />,
          group: "Supervise",
        },
        {
          label: "Audit",
          href: "/platform/audit",
          symbol: <Icon name="file-text" />,
          group: "Supervise",
        },
        {
          label: "Plans and quotas",
          href: "/platform/plans",
          symbol: <Icon name="data" />,
          group: "Plans and limits",
        },
        {
          label: "Signups",
          href: "/platform/signups",
          symbol: <Icon name="member" />,
          group: "Abuse and support",
        },
        {
          label: "Open a workspace (support view)",
          href: "/app",
          symbol: <Icon name="external" />,
          group: "Abuse and support",
        },
        // Shortcuts: nothing removed, only tucked away (collapsed section).
        {
          label: "Create an organization",
          href: "/platform?new=1",
          symbol: <Icon name="organization" />,
          group: SHORTCUTS,
        },
        {
          label: "Members",
          href: "/platform/members",
          symbol: <Icon name="member" />,
          group: SHORTCUTS,
        },
        {
          label: "Bots",
          href: "/platform/bots",
          symbol: <Icon name="bot" />,
          group: SHORTCUTS,
        },
        {
          label: "Change requests",
          href: "/platform/change-requests",
          symbol: <Icon name="change" />,
          group: SHORTCUTS,
        },
        {
          label: "Channels",
          href: "/platform/channels",
          symbol: <Icon name="conversations" />,
          group: SHORTCUTS,
        },
        ...visibleMenu({ isStaff: true, role: null }).map(
          ({ entry, href }) => ({
            label: entry.label,
            href,
            symbol: menuSymbol(entry),
            group: SHORTCUTS,
          }),
        ),
      ]
    : tenantId
      ? [
          { label: "Overview", href: base, symbol: <Icon name="overview" /> },
          ...(me?.is_platform_staff || caps.manage_bots
            ? [
                {
                  label: "Bots",
                  href: `${base}/bots`,
                  symbol: <Icon name="bot" />,
                  except: inConversations,
                },
              ]
            : []),
          {
            label: "Conversations",
            href: `${base}/inbox`,
            symbol: <Icon name="conversations" />,
            also: inConversations,
          },
          {
            label: "Contacts",
            href: `${base}/contacts`,
            symbol: <Icon name="contacts" />,
          },
          {
            label: "Insights",
            href: `${base}/analytics`,
            symbol: <Icon name="insights" />,
          },
          ...(assistantOn
            ? [
                {
                  label: "Assistant",
                  href: `${base}/assistant`,
                  symbol: <Icon name="sparkle" />,
                },
              ]
            : []),
          // Its own sidebar section; the pages are also tabs inside the Agent screen.
          ...(agentOn
            ? [
                {
                  label: "Agent settings",
                  href: `${base}/agent`,
                  symbol: <Icon name="bot" />,
                  group: "Agent",
                  // Settings is the index page: not active on the sub-pages below.
                  except: (path: string) => path.startsWith(`${base}/agent/`),
                },
                ...(
                  [
                    ["Store", "store", "organization"],
                    ["Actions", "actions", "check"],
                    ["Tickets", "tickets", "file-text"],
                    ["Refunds", "refunds", "change"],
                  ] as const
                ).map(([label, path, icon]) => ({
                  label,
                  href: `${base}/agent/${path}`,
                  symbol: <Icon name={icon} />,
                  group: "Agent",
                })),
              ]
            : []),
          // Channel pages: shown by role; the API still decides.
          ...visibleMenu({
            isStaff: false,
            role: orgRole,
            tenantId,
            metaNative,
          }).map(({ entry, href }) => ({
            label: entry.label,
            href,
            symbol: menuSymbol(entry),
            group: "Channels",
          })),
          ...(roleSatisfies(role, "admin")
            ? [
                {
                  label: "Request a change",
                  href: `${base}/settings/requests`,
                  symbol: <Icon name="change" />,
                },
                {
                  label: "Team",
                  href: `${base}/settings/members`,
                  symbol: <Icon name="team" />,
                },
                {
                  label: "Tenant data and audit",
                  href: `${base}/settings/data`,
                  symbol: <Icon name="data" />,
                },
              ]
            : []),
          ...(billing && orgRole === "owner"
            ? [
                {
                  label: "Billing",
                  href: `${base}/settings/billing`,
                  symbol: <Icon name="file-text" />,
                },
              ]
            : []),
        ]
      : [
          {
            label: "Organizations",
            href: "/app",
            symbol: <Icon name="external" />,
          },
        ];
  const destinations = [
    ...links,
    ...(!platform && tenantId
      ? [
          {
            label: "Inbox",
            href: `${base}/inbox`,
            symbol: <Icon name="inbox" />,
            paletteOnly: true,
          },
          {
            label: "Conversation history",
            href: `${base}/conversations`,
            symbol: <Icon name="conversations" />,
            paletteOnly: true,
          },
        ]
      : []),
    ...(!platform && me?.is_platform_staff
      ? [
          {
            label: "Platform admin",
            href: "/platform",
            symbol: <Icon name="external" />,
          },
        ]
      : []),
  ];
  const filtered = destinations.filter((link) =>
    link.label.toLowerCase().includes(query.toLowerCase()),
  );
  function openPalette() {
    drawer.current?.close();
    trigger.current = document.activeElement as HTMLElement;
    setQuery("");
    setSelected(0);
    palette.current?.showModal();
  }
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        openPalette();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  async function signOut() {
    await api.logout();
    await refresh();
    router.push("/login");
  }
  function active(link: Destination) {
    const { href } = link;
    if (link.except?.(pathname)) return false;
    if (link.also?.(pathname)) return true;
    return (
      pathname === href ||
      (href !== base &&
        href !== "/platform" &&
        href !== "/app" &&
        pathname.startsWith(`${href}/`))
    );
  }
  // Sidebar groups: daily work first, organization admin second, staff shortcuts last.
  const ORGANIZATION_LINKS = new Set([
    "Request a change",
    "Team",
    "Tenant data and audit",
  ]);
  const sectionFor = (link: Destination) =>
    link.group
      ? link.group
      : platform
        ? link.href === "/app"
          ? "Shortcuts"
          : "Administration"
        : link.href === "/platform"
          ? "Staff"
          : ORGANIZATION_LINKS.has(link.label)
            ? "Organization"
            : "Workspace";
  const sidebarLinks = destinations.filter((link) => !link.paletteOnly);
  const sections = [...new Set(sidebarLinks.map(sectionFor))];
  /** Sidebar and mobile drawer share this; ids and test hooks only on the sidebar copy. */
  const renderNavigation = (place: "sidebar" | "drawer") => {
    return (
      <>
        <div className="sidebar-top">
          <Link className="brand" href={platform ? "/platform" : "/app"}>
            <span className="brand-mark" aria-hidden="true">
              <BotMark size={22} />
            </span>
            <span className="brand-text">
              Business Mind
              <small>
                {platform ? "Platform console" : "Chatbot and channels"}
              </small>
            </span>
          </Link>
          {place === "sidebar" && (
            <button
              className="icon-button collapse-button"
              type="button"
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              onClick={() => setCollapsed(!collapsed)}
            >
              {collapsed ? (
                <>
                  <span className="rail-logo">
                    <BotMark size={22} />
                  </span>
                  <Icon name="panel-left-open" className="rail-open" />
                </>
              ) : (
                <Icon name="panel-left-close" />
              )}
            </button>
          )}
        </div>
        {me && (
          <WorkspaceSwitcher
            tenantId={tenantId}
            platform={platform}
            place={place}
            collapsed={place === "sidebar" ? collapsed : false}
            onCloseDrawer={() => drawer.current?.close()}
          />
        )}
        {me?.is_platform_staff && staffOrganizationsError && (
          <p className="sidebar-alert" role="alert">
            {staffOrganizationsError}
          </p>
        )}
        <nav
          aria-label={platform ? "Platform navigation" : "Workspace navigation"}
        >
          {sections.map((section) => {
            const items = sidebarLinks
              .filter((link) => sectionFor(link) === section)
              .map((link) => (
                <Link
                  key={`${link.label} ${link.href}`}
                  href={link.href}
                  title={link.label}
                  aria-current={active(link) ? "page" : undefined}
                  onClick={() => drawer.current?.close()}
                >
                  <span aria-hidden="true" className="nav-symbol">
                    {link.symbol}
                  </span>
                  <span>{link.label}</span>
                </Link>
              ));
            if (platform && section === SHORTCUTS) {
              const inside =
                sidebarLinks.some(
                  (link) =>
                    sectionFor(link) === SHORTCUTS && pathname === link.href,
                ) ||
                /^\/platform\/(members|bots|change-requests|channels|channels-overview|leads|messages|logs|instagram)/.test(
                  pathname,
                );
              return (
                <details
                  className="nav-section nav-shortcuts"
                  key={section}
                  open={inside}
                  data-testid={
                    place === "sidebar" ? "platform-shortcuts" : undefined
                  }
                >
                  <summary className="nav-caption">{section}</summary>
                  {items}
                </details>
              );
            }
            return (
              <div className="nav-section" key={section}>
                <p className="nav-caption">{section}</p>
                {items}
              </div>
            );
          })}
        </nav>
        <div className="sidebar-bottom">
          {me && (
            <div className="user-card">
              <Link
                href="/account"
                className="user-link"
                aria-label="Account"
                title="Account settings"
                onClick={() => drawer.current?.close()}
              >
                <span className="user-avatar" aria-hidden="true">
                  {(me.email ?? "").slice(0, 2).toUpperCase() || "U"}
                </span>
                <span className="user-meta">
                  <span className="user-email">{me.email}</span>
                  <small>
                    {platform
                      ? "Platform staff"
                      : orgRole
                        ? ORG_ROLE_LABEL[orgRole]
                        : (role ?? "Member")}
                  </small>
                </span>
              </Link>
              <span className="user-actions">
                <ThemeToggle />
                <button
                  className="icon-button"
                  type="button"
                  aria-label="Sign out"
                  title="Sign out"
                  onClick={() => void signOut()}
                >
                  <Icon name="logout" />
                </button>
              </span>
            </div>
          )}
        </div>
      </>
    );
  };
  return (
    <div
      className={`app-shell ${platform ? "platform-shell" : ""}`}
      data-collapsed={collapsed}
    >
      <a className="skip-link" href="#workspace-content">
        Skip to content
      </a>
      <aside className="sidebar">{renderNavigation("sidebar")}</aside>
      <div className="workspace-body">
        <header className="app-header">
          <button
            className="icon-button mobile-menu"
            type="button"
            aria-label="Open navigation"
            onClick={() => drawer.current?.showModal()}
          >
            <Icon name="menu" />
          </button>
          <nav aria-label="Breadcrumb" className="breadcrumbs">
            <Link href={platform ? "/platform" : "/app"}>
              {platform ? "Platform" : "Workspaces"}
            </Link>
            <Icon name="chevron-right" size={14} className="crumb-sep" />
            <span>
              {platform
                ? "Administration"
                : (organizationName ?? "Organizations")}
            </span>
            {tenantId && (
              <>
                <Icon name="chevron-right" size={14} className="crumb-sep" />
                <span aria-current="page">
                  {links.find((link) => active(link))?.label ??
                    pageLabel(pathname) ??
                    (me?.is_platform_staff ? "Bot workspace" : "Conversations")}
                </span>
              </>
            )}
          </nav>
          {assistantOn && !pathname.includes("/assistant") && (
            <button
              className="icon-button header-assistant"
              type="button"
              aria-label="Open assistant"
              onClick={() => window.dispatchEvent(new Event(ASSISTANT_TOGGLE))}
            >
              <Icon name="sparkle" />
            </button>
          )}
          <button
            className="search-trigger"
            type="button"
            onClick={openPalette}
            aria-label="Open command palette"
          >
            <Icon name="search" className="search-icon" size={15} />
            <span className="search-label">Search pages</span>
            <kbd>Ctrl K</kbd>
          </button>
        </header>
        <VerifyBanner />
        {!platform && tenantId && (
          <BillingBanner tenantId={tenantId} status={billing} />
        )}
        {!platform && tenantId && me?.is_platform_staff && !membership && (
          <p
            className="support-banner"
            role="status"
            data-testid="support-banner"
          >
            <strong>Support view.</strong> You are inside{" "}
            {organizationName ?? "a client organization"} as platform staff.
            Everything you do here is logged as you.
          </p>
        )}
        <div id="workspace-content" className="workspace-content" tabIndex={-1}>
          {children}
        </div>
      </div>
      <dialog
        ref={drawer}
        className="nav-drawer"
        aria-label="Workspace navigation"
        onClose={() => trigger.current?.focus()}
      >
        <button
          className="quiet-button"
          type="button"
          onClick={() => drawer.current?.close()}
        >
          Close navigation
        </button>
        {renderNavigation("drawer")}
      </dialog>
      <dialog
        ref={palette}
        className="command-palette"
        aria-labelledby="palette-title"
        onClose={() => trigger.current?.focus()}
      >
        <div className="dialog-heading">
          <h2 id="palette-title">Go to a page</h2>
          <button
            className="quiet-button"
            onClick={() => palette.current?.close()}
            type="button"
          >
            Close
          </button>
        </div>
        <label htmlFor="palette-query" className="sr-only">
          Search pages
        </label>
        <input
          id="palette-query"
          role="combobox"
          aria-expanded="true"
          aria-autocomplete="list"
          aria-activedescendant={
            filtered[selected] ? `palette-option-${selected}` : undefined
          }
          autoComplete="off"
          placeholder="Where would you like to go?"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setSelected(0);
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              setSelected((current) =>
                filtered.length
                  ? (current +
                      (event.key === "ArrowDown" ? 1 : -1) +
                      filtered.length) %
                    filtered.length
                  : 0,
              );
            }
            if (event.key === "Enter" && filtered[selected]) {
              event.preventDefault();
              router.push(filtered[selected].href);
              palette.current?.close();
            }
          }}
          aria-controls="palette-results"
          aria-describedby="palette-help"
        />
        <ul id="palette-results" role="listbox" aria-label="Pages">
          {filtered.map((link, index) => (
            // "Conversations" and the palette-only "Inbox" share an address: key by both.
            <li key={`${link.label} ${link.href}`} role="presentation">
              <Link
                id={`palette-option-${index}`}
                role="option"
                aria-selected={selected === index}
                data-selected={selected === index}
                href={link.href}
                onClick={() => palette.current?.close()}
              >
                {link.symbol} {link.label}
                <Icon name="arrow-right" size={14} />
              </Link>
            </li>
          ))}
        </ul>
        {!filtered.length && <p className="muted">No matching pages.</p>}
        <p id="palette-help" className="muted">
          Arrow keys to select · Enter to open · Escape to close
        </p>
      </dialog>
    </div>
  );
}
