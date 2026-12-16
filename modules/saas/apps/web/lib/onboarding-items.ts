/** What each screen checklist asks for, built from the setup state (texts in one place). */
import type { SetupCheckKey, SetupLock, SetupState, SetupStepKey } from "./api";

export type ChecklistGroup = "channels" | "bot" | "website" | "automations";

export interface ChecklistItem {
  key: SetupStepKey | SetupCheckKey;
  title: string;
  body: string;
  href: string;
  cta: string;
  done: boolean;
  skipped: boolean;
  lock: SetupLock | null;
}

export const GROUP_TEXT: Record<ChecklistGroup, { title: string; short: string }> = {
  channels: { title: "Connect your channels", short: "Channels" },
  bot: { title: "Get your assistant ready", short: "Assistant bot" },
  website: { title: "Put the chat on your website", short: "Website chat" },
  automations: { title: "Turn on automations", short: "Automations" },
};

export const GROUPS = Object.keys(GROUP_TEXT) as ChecklistGroup[];

export function checklistItems(
  tenant: string,
  state: SetupState,
  group: ChecklistGroup,
): ChecklistItem[] {
  const base = `/app/${tenant}`;
  const bot = state.bot_id ? `${base}/bots/${state.bot_id}` : null;
  const botPage = (page: string) => (bot ? `${bot}/${page}` : `${base}/bots`);
  const step = (key: SetupStepKey) => state.steps.find((s) => s.key === key);

  const fromStep = (
    key: SetupStepKey,
    title: string,
    body: string,
    href: string,
    cta: string,
  ): ChecklistItem => ({
    key,
    title,
    body,
    href,
    cta,
    done: step(key)?.status === "done",
    skipped: step(key)?.status === "skipped",
    lock: step(key)?.lock ?? null,
  });
  const check = (
    key: SetupCheckKey,
    title: string,
    body: string,
    href: string,
    cta: string,
    lock: SetupLock | null = null,
  ): ChecklistItem => ({
    key,
    title,
    body,
    href,
    cta,
    done: !!state.checks?.[key],
    skipped: !!state.skipped_items?.includes(key),
    lock,
  });

  const channelLock = step("channels")?.lock ?? null;
  const channel = (key: SetupCheckKey, name: string) =>
    check(
      key,
      `Connect ${name}`,
      `So customers can reach your bot on ${name}.`,
      `${base}/channels`,
      "Open channels",
      channelLock,
    );

  switch (group) {
    case "channels":
      return [
        channel("channel_whatsapp", "WhatsApp"),
        channel("channel_facebook", "Facebook"),
        channel("channel_instagram", "Instagram"),
      ];
    case "bot":
      return [
        fromStep("bot", "Create your bot", "The assistant that talks to your customers.", `${base}/bots`, "Open bots"),
        fromStep("documents", "Add your knowledge", "Pages and files it should answer from.", botPage("knowledge"), "Add knowledge"),
        check("tone", "Set its tone and rules", "How it should speak and what it must not do.", botPage("settings"), "Open settings"),
        fromStep("test", "Test your bot", "Ask it a few questions before customers do.", botPage("playground"), "Try it"),
      ];
    case "website":
      return [
        check("appearance", "Choose its look", "Colour, theme, picture and position.", botPage("settings"), "Open settings"),
        check("domain", "Allow your website", "Add the address where the chat may appear.", botPage("settings"), "Add address"),
        check("website_chat", "Install the chat", "Paste the code and get a first website chat.", botPage("install"), "Get the code"),
      ];
    case "automations":
      return [
        check("automation_created", "Create an automation", "For example a comment keyword that sends a message.", `${base}/automations`, "Open automations"),
        check("automation_on", "Switch it on", "An automation only works while it is on.", `${base}/automations`, "Open automations"),
        check("automation_ran", "See it work once", "Try it with a test account.", `${base}/automations`, "Open automations"),
      ];
  }
}

/** Done or deliberately skipped. */
export const settled = (item: ChecklistItem) => item.done || item.skipped;
