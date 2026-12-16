"use client";

import { Moon } from "lucide-react";
import { useEffect, useState } from "react";

import { Card, CardContent } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import {
  AWAY_CHANNEL_LABEL,
  awayHours,
  awayInput,
  getAwayMessage,
  saveAwayMessage,
  type AwayMessage,
} from "@/lib/away";
import { LinkButton, Notice, StatusBadge } from "@/lib/ui";

/**
 * The away message on the Automations page: its state, hours and on/off switch.
 * If it cannot be read the card stays away, so the rest of the page is unaffected.
 */
export function AwayMessageCard({
  tenantId,
  canManage,
}: {
  tenantId: string;
  canManage: boolean;
}) {
  const [rule, setRule] = useState<AwayMessage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAwayMessage(tenantId).then(
      (loaded) => {
        if (!cancelled) setRule(loaded);
      },
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, [tenantId]);

  if (!rule) return null;

  async function toggle(current: AwayMessage) {
    setBusy(true);
    setError(null);
    try {
      setRule(
        await saveAwayMessage(tenantId, {
          ...awayInput(current),
          enabled: !current.enabled,
        }),
      );
    } catch (caught) {
      setError(
        caught instanceof Error && caught.message
          ? caught.message
          : "The change could not be saved.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-testid="away-card" className="mb-3">
      {error && <Notice message={error} tone="error" scope="item" />}
      <Card>
        <CardContent className="flex flex-wrap items-center gap-3">
          <Moon
            aria-hidden="true"
            className="size-5 shrink-0 text-[var(--accent)]"
          />
          <div className="min-w-52 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2
                data-slot="away-title"
                className="m-0 text-base font-semibold"
              >
                Away message
              </h2>
              {rule.configured && (
                <StatusBadge value={rule.enabled ? "active" : "paused"} />
              )}
            </div>
            <p className="m-0 text-xs text-muted-foreground">
              {rule.configured
                ? `Open ${awayHours(rule)} · ${rule.channels
                    .map((channel) => AWAY_CHANNEL_LABEL[channel])
                    .join(" and ")} · sent ${rule.sent_count} times`
                : "Reply automatically to customers who write outside your working hours."}
            </p>
          </div>
          {canManage && rule.configured && (
            <Switch
              checked={rule.enabled}
              disabled={busy}
              onCheckedChange={() => toggle(rule)}
              aria-label="Run the away message"
            />
          )}
          {(canManage || rule.configured) && (
            <LinkButton href={`/app/${tenantId}/automations/away`}>
              {!canManage ? "View" : rule.configured ? "Edit" : "Set up"}
            </LinkButton>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
