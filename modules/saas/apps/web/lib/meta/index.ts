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
} from "./types";
export * as metaAutomations from "./automations";
