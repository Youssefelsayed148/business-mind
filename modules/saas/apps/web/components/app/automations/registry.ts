/**
 * The automation types the web app knows. The list, the "new automation" page and the
 * cards read from here, so a new type is one entry plus its form.
 *
 * Only comment automations exist on the server today: a new type also needs its own
 * server design, and its `id` must match the `kind` the API returns.
 */
import type { ComponentType } from "react";
import { MessageCircle, type LucideIcon } from "lucide-react";

import type { Automation, AutomationPlatform } from "@/lib/meta/automations";
import type { MetaAccount } from "@/lib/meta/types";

import { CommentAutomationForm } from "./comment-automation-form";

export interface AutomationTypeDefinition {
  id: Automation["kind"];
  title: string;
  description: string;
  icon: LucideIcon;
  channels: AutomationPlatform[];
  Form: ComponentType<{
    tenantId: string;
    /** Connected accounts on the type's channels, never empty. */
    accounts: MetaAccount[];
    preferredPlatform?: AutomationPlatform;
  }>;
}

const COMMENT_TO_DM: AutomationTypeDefinition = {
  id: "comment_to_dm",
  title: "Comment to private message",
  description:
    "When someone comments a keyword on your post, they get a private message.",
  icon: MessageCircle,
  channels: ["facebook", "instagram"],
  Form: CommentAutomationForm,
};

export const AUTOMATION_TYPES: AutomationTypeDefinition[] = [COMMENT_TO_DM];

export function automationType(
  kind: Automation["kind"],
): AutomationTypeDefinition {
  return AUTOMATION_TYPES.find((type) => type.id === kind) ?? COMMENT_TO_DM;
}
