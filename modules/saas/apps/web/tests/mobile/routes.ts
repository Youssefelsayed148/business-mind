import type { Page } from "@playwright/test";

import type { Role, Seed } from "./context";

export interface Route {
  /** Stable name used for the screenshot file and the baseline key. */
  id: string;
  role: Role;
  /** The path with its query; null when the seed did not produce what this page needs. */
  path: (s: Seed) => string | null;
  /** Gets the page into a state worth measuring (an open dialog, a second sign-in step). */
  act?: (page: Page, s: Seed) => Promise<void>;
}

const T = (s: Seed) => `/app/${s.tenant_id}`;
const B = (s: Seed) => `${T(s)}/bots/${s.bot_id}`;
const str = (s: Seed, key: string): string | null => {
  const v = s[key];
  return typeof v === "string" && v.length > 0 ? v : null;
};
const acct = (s: Seed, platform: string, nth = 0) =>
  s.accounts.filter((a) => a.platform === platform)[nth]?.id ?? null;

const pub = (id: string, p: string | ((s: Seed) => string | null)): Route => ({
  id,
  role: "public",
  path: typeof p === "string" ? () => p : p,
});
const owner = (id: string, p: (s: Seed) => string | null): Route => ({ id, role: "owner", path: p });
const staff = (id: string, p: string | ((s: Seed) => string | null)): Route => ({
  id,
  role: "staff",
  path: typeof p === "string" ? () => p : p,
});

export const ROUTES: Route[] = [
  // Public
  pub("home", "/"),
  pub("login", "/login"),
  pub("register", "/register"),
  pub("forgot-password", "/forgot-password"),
  pub("reset-password-bad", "/reset-password?token=not-a-real-token"),
  pub("reset-password-valid", (s) => {
    const t = str(s, "reset_token");
    return t ? `/reset-password?token=${t}` : null;
  }),
  pub("verify-email-bad", "/verify-email?token=not-a-real-token"),
  pub("verify-email-valid", (s) => {
    const t = str(s, "verify_token");
    return t ? `/verify-email?token=${t}` : null;
  }),
  pub("accept-invite-bad", "/accept-invite?token=not-a-real-token"),
  pub("accept-invite-valid", (s) => s.invite_link),
  pub("privacy", "/privacy"),
  pub("terms", "/terms"),
  pub("moved", "/moved?from=%2Fdashboard"),
  pub("data-deletion", "/data-deletion"),
  pub("opt-in-bad", "/opt-in/not-a-real-token"),
  pub("opt-in-valid", (s) => {
    const t = str(s, "opt_in_token");
    return t ? `/opt-in/${t}` : null;
  }),
  pub("widget-frame", (s) => (s.locator ? `/widget/frame?locator=${s.locator}` : null)),
  
  {
    id: "mfa-login",
    role: "public",
    path: (s) => (str(s, "mfa_email") ? "/login" : null),
    act: async (page, s) => {
      await page.locator('input[name="email"]').fill(String(s.mfa_email));
      await page.locator('input[name="password"]').fill(s.password);
      await page.getByRole("button", { name: "Sign in" }).click();
      await page.locator('input[name="mfa-code"]').waitFor();
    },
  },

  // Account (any signed-in person)
  owner("account", () => "/account"),
  {
    id: "account-mfa-setup",
    role: "owner",
    path: () => "/account",
    act: async (page) => {
      await page.getByTestId("mfa-start").click();
      await page.getByTestId("mfa-setup").waitFor();
    },
  },
  owner("account-ai-approvals", () => "/account/ai-approvals"),
  owner("accounts", () => "/accounts"),
  owner("connect-assistant", (s) => str(s, "oauth_query") && `/connect/assistant?${str(s, "oauth_query")}`),
  owner("widget-sample", (s) => (s.locator ? `/widget/sample?locator=${s.locator}` : null)),
  owner("connect-instagram", () => "/connect/instagram"),

  // Client workspace
  owner("organizations", () => "/app"),
  owner("overview", (s) => T(s)),
  owner("setup", (s) => `${T(s)}/setup`),
  owner("analytics", (s) => `${T(s)}/analytics`),
  owner("assistant", (s) => `${T(s)}/assistant`),
  owner("bots", (s) => `${T(s)}/bots`),
  owner("bot-overview", (s) => `${B(s)}/overview`),
  owner("bot-knowledge", (s) => `${B(s)}/knowledge`),
  owner("bot-playground", (s) => `${B(s)}/playground`),
  owner("bot-install", (s) => `${B(s)}/install`),
  owner("bot-settings", (s) => `${B(s)}/settings`),
  owner("bot-conversations", (s) => `${B(s)}/conversations`),
  owner("bot-conversation", (s) => (s.conversation_ids[0] ? `${B(s)}/conversations/${s.conversation_ids[0]}` : null)),
  owner("inbox", (s) => `${T(s)}/inbox`),
  owner("inbox-thread-ai", (s) => (s.conversation_ids[0] ? `${T(s)}/inbox/${s.conversation_ids[0]}` : null)),
  owner("inbox-thread-human", (s) => (s.conversation_ids[1] ? `${T(s)}/inbox/${s.conversation_ids[1]}` : null)),
  {
    ...owner("inbox-thread-sheet", (s) => (s.conversation_ids[1] ? `${T(s)}/inbox/${s.conversation_ids[1]}` : null)),
    act: async (page) => {
      const show = page.getByRole("button", { name: "Show conversation details" });
      if (await show.count()) await show.click(); // open by default on desktop
      await page.getByRole("complementary", { name: "Conversation details" }).waitFor();
    },
  },
  owner("history", (s) => `${T(s)}/conversations`),
  owner("contacts", (s) => `${T(s)}/contacts`),
  owner("contact-profile", (s) => (s.contact_ids[0] ? `${T(s)}/contacts/${s.contact_ids[0]}` : null)),
  owner("contact-links", (s) => `${T(s)}/contacts/links`),
  owner("channels", (s) => `${T(s)}/channels`),
  owner("whatsapp", (s) => `${T(s)}/whatsapp`),
  owner("whatsapp-contacts", (s) => `${T(s)}/whatsapp/contacts`),
  owner("whatsapp-templates", (s) => `${T(s)}/whatsapp/templates`),
  owner("whatsapp-campaigns", (s) => `${T(s)}/whatsapp/campaigns`),
  owner("whatsapp-campaign-new", (s) => `${T(s)}/whatsapp/campaigns/new`),
  owner("whatsapp-campaign", (s) => {
    const id = str(s, "campaign_id");
    return id && `${T(s)}/whatsapp/campaigns/${id}`;
  }),
  owner("whatsapp-qr", (s) => `${T(s)}/whatsapp/qr-codes`),
  owner("whatsapp-health", (s) => `${T(s)}/whatsapp/health`),
  owner("facebook", (s) => `${T(s)}/facebook`),
  owner("facebook-campaigns", (s) => `${T(s)}/facebook/campaigns`),
  owner("facebook-pages", (s) => `${T(s)}/facebook/pages`),
  owner("instagram", (s) => `${T(s)}/instagram`),
  owner("instagram-accounts", (s) => `${T(s)}/instagram/accounts`),
  owner("instagram-account", (s) => {
    const id = acct(s, "instagram");
    return id && `${T(s)}/instagram/accounts/${id}`;
  }),
  owner("instagram-automations", (s) => `${T(s)}/instagram/automations`),
  owner("automations", (s) => `${T(s)}/automations`),
  owner("automation-new", (s) => `${T(s)}/automations/new`),
  owner("automation", (s) => {
    const id = str(s, "automation_id");
    return id && `${T(s)}/automations/${id}`;
  }),
  owner("settings-billing", (s) => `${T(s)}/settings/billing`),
  owner("settings-upgrade", (s) => `${T(s)}/settings/upgrade`),
  owner("settings-payment-needed", (s) => `${T(s)}/settings/payment-needed`),
  owner("settings-requests", (s) => `${T(s)}/settings/requests`),
  owner("settings-data", (s) => `${T(s)}/settings/data`),
  owner("settings-members", (s) => `${T(s)}/settings/members`),

  // Staff console
  staff("platform", "/platform"),
  staff("platform-operations", "/platform/operations"),
  staff("platform-audit", "/platform/audit"),
  staff("platform-plans", "/platform/plans"),
  staff("platform-signups", "/platform/signups"),
  staff("platform-change-requests", "/platform/change-requests"),
  staff("platform-bots", "/platform/bots"),
  staff("platform-members", "/platform/members"),
  staff("platform-member", (s) => {
    const id = str(s, "owner_user_id");
    return id && `/platform/members/${id}`;
  }),
  staff("platform-client", (s) => `/platform/clients/${s.tenant_id}`),
  staff("platform-channels", "/platform/channels"),
  staff("platform-leads", "/platform/leads"),
  staff("platform-messages", "/platform/messages"),
  staff("platform-logs", "/platform/logs"),
  staff("platform-many", "/platform/many"),
  staff("platform-instagram", "/platform/instagram"),
  staff("platform-instagram-accounts", "/platform/instagram/accounts"),
  staff("platform-instagram-conversations", "/platform/instagram/conversations"),
  staff("platform-instagram-campaigns", "/platform/instagram/campaigns"),
  staff("platform-instagram-campaign-new", "/platform/instagram/campaigns/new"),
  staff("platform-instagram-campaign", (s) => {
    const id = str(s, "ig_campaign_id");
    return id && `/platform/instagram/campaigns/${id}`;
  }),
  staff("platform-instagram-campaign-stats", (s) => {
    const id = str(s, "ig_campaign_id");
    return id && `/platform/instagram/campaigns/${id}/stats`;
  }),
];
