/** Native Business Mind Meta client (Phase D). Components: `@/lib/meta/components`. */
export {
  MetaError,
  listMetaAccounts,
  metaFailureKind,
  metaFetch,
  platformMetaPath,
  tenantMetaPath,
  type MetaRequestInit,
} from "./client";
export { META_COPY } from "./copy";
export {
  useMetaAccounts,
  useMetaNative,
  useMetaResource,
  type MetaResourceState,
} from "./hooks";
export {
  META_PLATFORMS,
  type MetaAccount,
  type MetaAccountStatus,
  type MetaDeliveryStatus,
  type MetaFailure,
  type MetaPlatform,
  type InstagramAccount,
  type InstagramConnectResult,
  type InstagramConnectStart,
  type InstagramLoginMode,
  type InstagramMedia,
  type InstagramMediaPage,
} from "./types";
export * as metaAutomations from "./automations";
export {
  getMetaOverview,
  getStaffChannelsOverview,
  listStaffLeads,
  listStaffLogs,
  listStaffMessages,
  META_CHANNEL_LABEL,
  META_CHANNELS,
  retryStaffMessage,
  staffLeadsExportUrl,
  type MetaChannel,
  type MetaChannelActivity,
  type MetaOverview,
  type StaffChannelsOverview,
  type StaffLead,
  type StaffLog,
  type StaffMessage,
} from "./staff";
export {
  INSTAGRAM_CALLBACK_PATH,
  disconnectInstagramAccount,
  finishInstagramConnect,
  getInstagramAccount,
  hardDeleteInstagramAccount,
  instagramAsAccount,
  listInstagramAccounts,
  listInstagramMedia,
  safeReturnPath,
  setInstagramAi,
  startInstagramConnect,
  takePendingInstagramConnect,
  type InstagramPendingConnect,
} from "./instagram";
export {
  connectWhatsappNumber,
  runWhatsappEmbeddedSignup,
  WhatsappSignupError,
  type WhatsappSignupResult,
  disconnectWhatsappNumber,
  hardDeleteWhatsappNumber,
  listWhatsappNumbers,
  setWhatsappNumberAi,
  whatsappNumberAsAccount,
  whatsappNumberName,
} from "./whatsapp";
export type { WhatsappNumber } from "./types";
