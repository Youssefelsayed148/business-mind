import { Bot as BotIcon } from "lucide-react";

import { Card, CardContent, CardFooter } from "@/components/ui/card";
import type { Bot } from "@/lib/api";
import { humanLabel } from "@/lib/labels";
import { LinkButton, StatusBadge } from "@/lib/ui";

/** One assistant: what it is, its state, and the way into it. */
export function BotCard({ tenantId, bot }: { tenantId: string; bot: Bot }) {
  const business = bot.config?.business_name?.trim();
  const description = bot.config?.business_description?.trim();
  return (
    <Card className="h-full">
      <CardContent className="flex flex-1 flex-col gap-3">
        <div className="flex items-start gap-3">
          <span
            aria-hidden="true"
            className="grid size-10 shrink-0 place-items-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]"
          >
            <BotIcon className="size-5" />
          </span>
          <div className="min-w-0 flex-1">
            <h2
              data-slot="bot-card-name"
              className="bot-card-name m-0 text-base leading-snug font-semibold [overflow-wrap:anywhere]">
              <bdi>{bot.name}</bdi>
            </h2>
            {business && (
              <p
                data-slot="bot-card-business"
                className="m-0 truncate text-xs text-muted-foreground"
              >
                <bdi>{business}</bdi>
              </p>
            )}
          </div>
          <StatusBadge value={bot.status} data-status={bot.status}>
            {humanLabel(bot.status)}
          </StatusBadge>
        </div>
        {description && (
          <p
            data-slot="bot-card-description"
            className="m-0 line-clamp-2 text-muted-foreground"
            dir="auto"
          >
            {description}
          </p>
        )}
      </CardContent>
      <CardFooter className="justify-end">
        <LinkButton
          variant="secondary"
          size="sm"
          href={`/app/${tenantId}/bots/${bot.id}/settings`}
          aria-label={`Open ${bot.name}`}
        >
          Open
        </LinkButton>
      </CardFooter>
    </Card>
  );
}
