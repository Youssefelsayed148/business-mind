"use client";

/**
 * The shared frame of the WhatsApp outreach pages (Phase 4C): the section tabs, the number
 * (WhatsApp account) picker and the outreach banners. It ports
 * `components/whatsapp/WhatsappShell.tsx` from the old dashboard. The layout puts it inside
 * a RoleGate, so it only runs for an Admin or Owner.
 *
 * Phase D (D2b): the numbers come from Business Mind and the contacts, templates and QR code
 * pages use the native routes (`outreach` in the context); the paused/disabled banners read
 * D2c's native health and link to the native campaigns page. D8: the Many-backed frame and its
 * resume dialog are gone; with `meta_native` off the number list shows its not-available state.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { ApiError } from "@/lib/api";
import { MetaError } from "@/lib/meta";
import { listWaHealth } from "@/lib/meta/whatsapp-campaigns";
import { listWhatsappOutreachAccounts } from "@/lib/meta/whatsapp-outreach";
import { PageState, type PageStatus } from "@/lib/page-state";
import { usePageData } from "@/lib/use-page-data";
import { Field, LinkButton, PageHeader, Toast } from "@/lib/ui";
import type { OutreachHealth, WhatsappAccount } from "@/lib/whatsapp-types";

import { ChannelBadge } from "@/lib/section-tabs";
import { useSwipeRow } from "@/lib/swipe-row";

import { nativeOutreachApi, type OutreachApi } from "./outreach-api";

import "@/app/whatsapp-screen.css";

export type WhatsappContextValue = {
  tenantId: string;
  account: WhatsappAccount;
  accounts: WhatsappAccount[];
  setAccountId: (id: string) => void;
  health: OutreachHealth | null;
  healthStatus: PageStatus;
  refreshHealth: () => void;
  /** Outreach is switched off for the whole platform: viewing works, sending does not. */
  outreachDisabled: boolean;
  /** A short transient message (a success or a warning, never an error of an action). */
  notify: (message: string, tone?: "info" | "error") => void;
  /** Contacts, templates and QR codes (Business Mind's native routes). */
  outreach: OutreachApi;
};

const WhatsappContext = createContext<WhatsappContextValue | null>(null);

export function useWhatsapp(): WhatsappContextValue {
  const value = useContext(WhatsappContext);
  if (!value) throw new Error("useWhatsapp must be used inside WhatsappShell");
  return value;
}

/** The plain message of a failed action (never a status code). */
export function actionMessage(caught: unknown, fallback: string): string {
  return caught instanceof ApiError && caught.message
    ? caught.message
    : fallback;
}

const SECTIONS = [
  { segment: "contacts", label: "Contacts" },
  { segment: "templates", label: "Templates" },
  { segment: "campaigns", label: "Campaigns" },
  { segment: "qr-codes", label: "QR codes" },
  { segment: "health", label: "Health" },
] as const;

export function accountLabel(account: WhatsappAccount): string {
  return account.display_phone_number || account.phone_number_id;
}

/** Sections that load their own native data (D2c); the others use the number frame. */
const NATIVE_SECTIONS: ReadonlySet<string> = new Set(["campaigns", "health"]);

function WhatsappTabs({ base, pathname }: { base: string; pathname: string }) {
  const row = useSwipeRow<HTMLElement>();
  return (
    <div className="channel-tabbar">
      <ChannelBadge channel="whatsapp" name="WhatsApp" />
      <nav
        ref={row}
        className="section-tabs swipe-row"
        data-scroll-ok
        aria-label="WhatsApp section"
        data-testid="wa-tabs"
      >
        {SECTIONS.map((section) => {
          const href = `${base}/${section.segment}`;
          const active = pathname === href || pathname.startsWith(`${href}/`);
          return (
            <Link
              key={section.segment}
              href={href}
              data-active={active ? "true" : "false"}
              data-testid={`wa-tab-${section.segment}`}
              aria-current={active ? "page" : undefined}
            >
              {section.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}

export function WhatsappShell({
  tenantId,
  children,
}: {
  tenantId: string;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "";
  const base = `/app/${tenantId}/whatsapp`;
  const segment = pathname.startsWith(`${base}/`)
    ? pathname.slice(base.length + 1).split("/")[0]
    : "";
  if (NATIVE_SECTIONS.has(segment))
    return (
      <main className="wa-page" data-testid="whatsapp-shell" data-native="true">
        <WhatsappTabs base={base} pathname={pathname} />
        {children}
      </main>
    );
  return <NumberFrame tenantId={tenantId}>{children}</NumberFrame>;
}

function NumberFrame({
  tenantId,
  children,
}: {
  tenantId: string;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "";
  const [toast, setToast] = useState<{
    message: string;
    tone: "info" | "error";
  } | null>(null);
  const notify = useCallback(
    (message: string, tone: "info" | "error" = "info") =>
      setToast({ message, tone }),
    [],
  );
  const { data, status } = usePageData<WhatsappAccount[]>(
    () => listWhatsappOutreachAccounts(tenantId),
    tenantId,
    {
      isEmpty: (rows) => rows.length === 0,
      emptyMessage:
        "No WhatsApp number is connected. Connect a number from Channels before using outreach.",
    },
  );
  const base = `/app/${tenantId}/whatsapp`;
  const channelsLink = (
    <LinkButton href={`/app/${tenantId}/channels#whatsapp`}>
      Open channels
    </LinkButton>
  );
  const shown: PageStatus =
    status.kind === "empty" ? { ...status, action: channelsLink } : status;
  return (
    <main className="wa-page" data-testid="whatsapp-shell">
      <WhatsappTabs base={base} pathname={pathname} />
      {(shown.kind === "empty" || shown.kind === "failed") && (
        <PageHeader
          title="WhatsApp"
          purpose="Contacts, templates, campaigns, QR codes and health for your connected WhatsApp number."
        />
      )}
      <PageState status={shown} homeHref={`/app/${tenantId}`}>
        {data && (
          <AccountScope
            key={tenantId}
            tenantId={tenantId}
            accounts={data}
            notify={notify}
          >
            {children}
          </AccountScope>
        )}
      </PageState>
      {toast && (
        <Toast
          message={toast.message}
          tone={toast.tone}
          onDismiss={() => setToast(null)}
        />
      )}
    </main>
  );
}

function AccountScope({
  tenantId,
  accounts,
  notify,
  children,
}: {
  tenantId: string;
  accounts: WhatsappAccount[];
  notify: WhatsappContextValue["notify"];
  children: ReactNode;
}) {
  const [accountId, setAccountId] = useState(accounts[0].id);
  const account = accounts.find((item) => item.id === accountId) ?? accounts[0];
  const {
    data: health,
    status: healthStatus,
    reload,
  } = usePageData<OutreachHealth>(
    () => nativeOutreachHealth(tenantId, account),
    account.id,
  );
  const outreach = useMemo(() => nativeOutreachApi(tenantId), [tenantId]);
  const outreachDisabled = health?.outreach_enabled === false;
  const value = useMemo<WhatsappContextValue>(
    () => ({
      tenantId,
      account,
      accounts,
      setAccountId,
      health,
      healthStatus,
      refreshHealth: reload,
      outreachDisabled,
      notify,
      outreach,
    }),
    [
      tenantId,
      account,
      accounts,
      health,
      healthStatus,
      reload,
      outreachDisabled,
      notify,
      outreach,
    ],
  );
  return (
    <WhatsappContext.Provider value={value}>
      <div className="wa-account">
        <Field label="Number">
          {(control) => (
            <select
              {...control}
              dir="ltr"
              data-testid="wa-account-select"
              value={account.id}
              onChange={(event) => setAccountId(event.target.value)}
            >
              {accounts.map((item) => (
                <option key={item.id} value={item.id}>
                  {accountLabel(item)}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      {outreachDisabled && (
        <div className="wa-banner" data-tone="danger" data-testid="wa-disabled">
          <strong>WhatsApp outreach is disabled globally</strong>
          <p>
            Viewing data is still available. Sending, starting and resuming are
            disabled until a server administrator enables outreach.
          </p>
        </div>
      )}
      {health?.outreach_paused && (
        <div className="wa-banner" data-tone="warning" data-testid="wa-paused">
          <div>
            <strong>Outreach paused</strong>
            <p dir="auto">
              Reason: {health.outreach_paused_reason || "No reason provided"}
            </p>
          </div>
          {/* Native campaigns resume with a note on their own page (D2c). */}
          <LinkButton
            href={`/app/${tenantId}/whatsapp/campaigns`}
            data-testid="wa-resume-open"
          >
            Open campaigns
          </LinkButton>
        </div>
      )}
      {children}
    </WhatsappContext.Provider>
  );
}

/** D2c's native health row for this number, in the frame's outreach-health shape. */
async function nativeOutreachHealth(
  tenantId: string,
  account: WhatsappAccount,
): Promise<OutreachHealth> {
  const row = (await listWaHealth(tenantId)).find(
    (item) => item.account_id === account.id,
  );
  if (!row)
    throw new MetaError(
      "not_available",
      "NOT_AVAILABLE",
      404,
      "Not available.",
    );
  return {
    quality_rating: row.quality_rating,
    messaging_limit_tier: row.messaging_limit_tier,
    outreach_paused: row.outreach_paused,
    outreach_paused_reason: row.outreach_paused_reason,
    outreach_paused_at: row.outreach_paused_at,
    health_checked_at: row.health_checked_at,
    health_age_seconds: row.health_age_seconds,
    sent_recipient_count_24h: row.sent_recipient_count_24h,
    daily_cap: row.daily_cap,
    outreach_enabled: true,
    ctwa_counts_as_consent: row.ctwa_counts_as_consent,
    transactional_utility_attested: row.transactional_utility_attested,
    opt_in_keywords: account.opt_in_keywords ?? null,
    opt_out_keywords: null,
    outreach_daily_cap: row.daily_cap,
  };
}
