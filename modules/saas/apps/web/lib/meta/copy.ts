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
  shell: {
    title: "Channels (native)",
    description:
      "Meta channels served by Business Mind. Connect and manage them on the Channels page.",
    openChannels: "Open Channels",
  },
} as const;
