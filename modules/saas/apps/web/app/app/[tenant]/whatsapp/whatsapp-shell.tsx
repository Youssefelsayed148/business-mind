"use client";

/**
 * The shared frame of the WhatsApp outreach pages (Phase 4C): the section tabs, the number
 * (WhatsApp account) picker, the outreach banners and the resume-with-note dialog. It ports
 * `components/whatsapp/WhatsappShell.tsx` from the old dashboard. The layout puts it inside
 * a RoleGate, so it only runs for an Admin or Owner.
 *
 * Phase D (D2b): with `meta_native` on, the numbers come from Business Mind and the contacts,
 * templates and QR code pages use the native routes (`outreach` in the context); the
 * paused/disabled banners read D2c's native health and link to the native campaigns page.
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
import { MetaError, useMetaNative } from "@/lib/meta";
import { MetaLoading } from "@/lib/meta/components";
import { listWaHealth } from "@/lib/meta/whatsapp-campaigns";
import { listWhatsappOutreachAccounts } from "@/lib/meta/whatsapp-outreach";
import { manyRequest, ManyError } from "@/lib/many";
import { PageState, type PageStatus } from "@/lib/page-state";
import { useManyData } from "@/lib/use-many";
import {
  Button,
  Dialog,
  Field,
  LinkButton,
  Loading,
  Notice,
  PageHeader,
  Toast,
} from "@/lib/ui";
import type {
  OutreachHealth,
  WhatsappAccount,
  WhatsappCampaign,
} from "@/lib/whatsapp-types";

import { ChannelBadge } from "@/lib/section-tabs";
import { useSwipeRow } from "@/lib/swipe-row";

import {
  manyOutreachApi,
  nativeOutreachApi,
  type OutreachApi,
} from "./outreach-api";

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
  /** Business Mind's native routes serve the outreach pages (`meta_native` on). */
  native: boolean;
  /** Contacts, templates and QR codes: native or Many, by `native`. */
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
  return (caught instanceof ManyError || caught instanceof ApiError) &&
    caught.message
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

/**
 * Sections served by Business Mind itself while `meta_native` is on (Phase D). They load
 * their own data, so the frame makes no Many call for them; the other sections keep the
 * Many-backed frame until their lane moves them.
 */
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
  const flag = useMetaNative();
  if (flag.loading) return <MetaLoading />;
  return (
    <ShellFrame tenantId={tenantId} native={flag.enabled}>
      {children}
    </ShellFrame>
  );
}

function ShellFrame({
  tenantId,
  native,
  children,
}: {
  tenantId: string;
  native: boolean;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "";
  const base = `/app/${tenantId}/whatsapp`;
  const segment = pathname.startsWith(`${base}/`)
    ? pathname.slice(base.length + 1).split("/")[0]
    : "";
  // D2c sections load their own native data; the rest use the account frame (D2b: native or Many).
  if (native && NATIVE_SECTIONS.has(segment))
    return (
      <main className="wa-page" data-testid="whatsapp-shell" data-native="true">
        <WhatsappTabs base={base} pathname={pathname} />
        {children}
      </main>
    );
  return (
    <ManyWhatsappShell tenantId={tenantId} native={native}>
      {children}
    </ManyWhatsappShell>
  );
}

function ManyWhatsappShell({
  tenantId,
  native,
  children,
}: {
  tenantId: string;
  native: boolean;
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
  const { data, status } = useManyData<WhatsappAccount[]>(
    () =>
      native
        ? listWhatsappOutreachAccounts(tenantId)
        : manyRequest<WhatsappAccount[]>(
            { kind: "org", tenantId },
            "GET",
            "whatsapp/accounts",
          ),
    `${tenantId}:${native ? "native" : "many"}`,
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
            native={native}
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
  native,
  accounts,
  notify,
  children,
}: {
  tenantId: string;
  native: boolean;
  accounts: WhatsappAccount[];
  notify: WhatsappContextValue["notify"];
  children: ReactNode;
}) {
  const [accountId, setAccountId] = useState(accounts[0].id);
  const account = accounts.find((item) => item.id === accountId) ?? accounts[0];
  const [resumeOpen, setResumeOpen] = useState(false);
  const {
    data: health,
    status: healthStatus,
    reload,
  } = useManyData<OutreachHealth>(
    () =>
      native
        ? nativeOutreachHealth(tenantId, account)
        : manyRequest<OutreachHealth>(
            { kind: "org", tenantId },
            "GET",
            `whatsapp/accounts/${account.id}/outreach-health`,
          ),
    account.id,
  );
  const outreach = useMemo(
    () => (native ? nativeOutreachApi(tenantId) : manyOutreachApi(tenantId)),
    [native, tenantId],
  );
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
      native,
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
      native,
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
          {native ? (
            // Native campaigns resume with a note on their own page (D2c).
            <LinkButton
              href={`/app/${tenantId}/whatsapp/campaigns`}
              data-testid="wa-resume-open"
            >
              Open campaigns
            </LinkButton>
          ) : (
            <Button
              variant="quiet"
              data-testid="wa-resume-open"
              disabled={outreachDisabled}
              onClick={() => setResumeOpen(true)}
            >
              Resume with note
            </Button>
          )}
        </div>
      )}
      {children}
      <Dialog
        open={resumeOpen}
        onClose={() => setResumeOpen(false)}
        title="Resume outreach"
        className="wa-dialog"
        data-testid="wa-resume-dialog"
      >
        <ResumeForm
          tenantId={tenantId}
          accountId={account.id}
          onClose={() => setResumeOpen(false)}
          onDone={() => {
            notify(
              "Campaign resumed. Outreach health was re-checked by the server.",
            );
            reload();
          }}
        />
      </Dialog>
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

function ResumeForm({
  tenantId,
  accountId,
  onClose,
  onDone,
}: {
  tenantId: string;
  accountId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { data, status } = useManyData<WhatsappCampaign[]>(
    () =>
      manyRequest<WhatsappCampaign[]>(
        { kind: "org", tenantId },
        "GET",
        `whatsapp/campaigns?account_id=${accountId}&campaign_status=paused`,
      ),
    accountId,
  );
  const [picked, setPicked] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const campaignId = picked || data?.[0]?.id || "";
  async function resume() {
    setBusy(true);
    setError(null);
    try {
      await manyRequest(
        { kind: "org", tenantId },
        "POST",
        `whatsapp/campaigns/${campaignId}/resume`,
        { note: note.trim() },
      );
      onDone();
      onClose();
    } catch (caught) {
      setError(actionMessage(caught, "Could not resume the campaign."));
    } finally {
      setBusy(false);
    }
  }
  if (status.kind === "loading") return <Loading />;
  return (
    <div className="wa-form">
      <p className="muted">
        A fresh, non-red health check is required. Your note is saved to the
        audit log.
      </p>
      {error && <Notice message={error} tone="error" scope="item" />}
      {status.kind === "failed" ? (
        <Notice message="Could not load paused campaigns." tone="error" />
      ) : !data || data.length === 0 ? (
        <p className="muted" data-testid="wa-resume-none">
          There is no paused campaign to resume. Account outreach remains paused
          until a campaign can be resumed.
        </p>
      ) : (
        <>
          <Field label="Paused campaign">
            {(control) => (
              <select
                {...control}
                dir="auto"
                value={campaignId}
                onChange={(event) => setPicked(event.target.value)}
              >
                {data.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Required resume note" required>
            {(control) => (
              <textarea
                {...control}
                dir="auto"
                rows={3}
                value={note}
                placeholder="Why is it safe to resume?"
                onChange={(event) => setNote(event.target.value)}
              />
            )}
          </Field>
        </>
      )}
      <div className="action-row">
        <Button variant="quiet" onClick={onClose}>
          Cancel
        </Button>
        <Button
          data-testid="wa-resume-submit"
          onClick={resume}
          disabled={!campaignId || !note.trim() || busy}
        >
          {busy ? "Resuming…" : "Resume"}
        </Button>
      </div>
    </div>
  );
}
