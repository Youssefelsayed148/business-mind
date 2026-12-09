/**
 * Every user-facing string of the native Meta screens, in one key map (plan section 5b).
 * Components read from here; nothing in lib/meta hard-codes copy.
 */
import type {
  MetaAccountStatus,
  MetaDeliveryStatus,
  MetaFailure,
  MetaPlatform,
} from "./types";

export const META_COPY = {
  platform: {
    whatsapp: "WhatsApp",
    facebook: "Facebook",
    instagram: "Instagram",
  } satisfies Record<MetaPlatform, string>,
  accountStatus: {
    connected: "Connected",
    needs_reauth: "Needs reconnecting",
    disconnected: "Disconnected",
  } satisfies Record<MetaAccountStatus, string>,
  deliveryStatus: {
    queued: "Queued",
    sent: "Sent",
    delivered: "Delivered",
    read: "Read",
    failed: "Not delivered",
  } satisfies Record<MetaDeliveryStatus, string>,
  failure: {
    forbidden: "Your role cannot open this page.",
    not_available: "This page is not available yet.",
    session: "Your session has ended. Sign in again.",
    unavailable: "The channel service is not available right now. Try again.",
    error: "Something went wrong. Try again.",
  } satisfies Record<MetaFailure, string>,
  connect: {
    idle: (platform: string) => `Connect ${platform}`,
    busy: (platform: string) => `Connecting ${platform}...`,
    failed: (platform: string) =>
      `${platform} could not be connected. Try again.`,
    forbidden: "Only an admin can connect channels.",
  },
  account: {
    externalId: "ID",
    listLabel: (platform: string) => `${platform} accounts`,
  },
  states: {
    loading: "Loading channels...",
    empty: "No channel is connected yet.",
    emptyPlatform: (platform: string) => `No ${platform} account is connected yet.`,
    retry: "Try again",
    goBack: "Go back",
    signIn: "Sign in",
  },
  facebook: {
    title: "Facebook Pages",
    purpose:
      "Messenger conversations of your connected Pages land in the inbox; the bot answers within Meta's 24-hour window.",
    pagesPurpose:
      "The Pages connected to this organization. Admins connect, pause the bot or disconnect a Page here.",
    connected: (count: number) =>
      count === 1 ? "1 Page connected." : `${count} Pages connected.`,
    conflicts: (names: string) =>
      `Already connected to another organization: ${names}.`,
    aiLabel: "Bot answers",
    aiHint: "Off: messages still reach the inbox for your team.",
    aiFailed: "The bot setting could not be saved. Try again.",
    disconnect: "Disconnect",
    disconnectTitle: (name: string) => `Disconnect ${name}?`,
    disconnectBody:
      "The Page stops receiving and sending messages here. You can connect it again later.",
    disconnected: "Facebook Page disconnected.",
    hardDelete: "Delete permanently",
    hardDeleteTitle: (name: string) => `Delete ${name} permanently?`,
    hardDeleteBody:
      "This permanently deletes the Page, its conversations and its token. This cannot be undone.",
    deleted: "Facebook Page permanently deleted.",
    actionFailed: "The Page could not be changed. Try again.",
    readOnly: "Read only",
  },
  shell: {
    title: "Channels (native)",
    description:
      "Meta channels served by Business Mind. Connect and manage them on the Channels page.",
    openChannels: "Open Channels",
  },
} as const;
