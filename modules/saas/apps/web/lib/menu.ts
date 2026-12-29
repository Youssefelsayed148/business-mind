/**
 * The menu tree from docs/PHASE-4-PLAN.md section 12.2, as data (Phase 4B).
 *
 * `shipped` is false until the page exists (4C and 4D), so the sidebar never links to a
 * page that is not there. A hidden item is a courtesy: the API still checks every call.
 */
import { orgRoleSatisfies, type OrgRole } from "./org-role";

export interface MenuEntry {
  group:
    | "Channels (staff)"
    | "Instagram (staff)"
    | "Channels"
    | "WhatsApp"
    | "Facebook"
    | "Instagram"
    | "Automations";
  label: string;
  /** Path below `/app/[tenant]` (client) or an absolute `/platform/...` path (staff). */
  path: string;
  staffOnly?: boolean;
  /** Smallest organization role that sees it (client items only). */
  minimumRole?: OrgRole;
  shipped: boolean;
  /** Shown only while the native Meta engine is on (META_NATIVE_ENABLED, D5c). */
  nativeOnly?: boolean;
}

export const MENU: readonly MenuEntry[] = [
  // Staff, under /platform.
  {
    group: "Channels (staff)",
    label: "Channels overview",
    path: "/platform/channels-overview",
    staffOnly: true,
    shipped: true,
  },
  {
    group: "Channels (staff)",
    label: "Leads",
    path: "/platform/leads",
    staffOnly: true,
    shipped: true,
  },
  {
    group: "Channels (staff)",
    label: "Messages",
    path: "/platform/messages",
    staffOnly: true,
    shipped: true,
  },
  {
    group: "Channels (staff)",
    label: "Logs",
    path: "/platform/logs",
    staffOnly: true,
    shipped: true,
  },
  // One entry per channel; the pages are tabs inside it (accounts, campaigns, conversations).
  {
    group: "Instagram (staff)",
    label: "Instagram",
    path: "/platform/instagram",
    staffOnly: true,
    shipped: true,
  },
  // Client, under /app/[tenant].
  {
    group: "Channels",
    label: "Channels",
    path: "/channels",
    minimumRole: "viewer",
    shipped: true,
  },
  // One entry per channel; contacts, templates, campaigns and health are tabs inside it.
  {
    group: "WhatsApp",
    label: "WhatsApp",
    path: "/whatsapp",
    minimumRole: "admin",
    shipped: true,
  },
  {
    group: "Facebook",
    label: "Facebook",
    path: "/facebook",
    minimumRole: "viewer",
    shipped: true,
  },
  // D5c: native Instagram; hidden while the native engine is off.
  {
    group: "Instagram",
    label: "Instagram",
    path: "/instagram",
    minimumRole: "viewer",
    shipped: true,
    nativeOnly: true,
  },
  {
    group: "Automations",
    label: "Automations",
    path: "/automations",
    minimumRole: "viewer",
    shipped: true,
  },
];

/** Entries this person sees. `tenantId` is needed for client entries. */
export function visibleMenu(options: {
  isStaff: boolean;
  role: OrgRole | null;
  tenantId?: string;
  /** META_NATIVE_ENABLED as the API reports it; native-only entries need it. */
  metaNative?: boolean;
}): { entry: MenuEntry; href: string }[] {
  const out: { entry: MenuEntry; href: string }[] = [];
  for (const entry of MENU) {
    if (!entry.shipped) continue;
    if (entry.nativeOnly && !options.metaNative) continue;
    if (entry.staffOnly) {
      if (options.isStaff) out.push({ entry, href: entry.path });
      continue;
    }
    if (!options.tenantId) continue;
    if (
      entry.minimumRole &&
      !orgRoleSatisfies(options.role, entry.minimumRole)
    ) {
      continue;
    }
    out.push({ entry, href: `/app/${options.tenantId}${entry.path}` });
  }
  return out;
}
