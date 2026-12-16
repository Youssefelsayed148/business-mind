"use client";

import { useState } from "react";
import { Moon } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { AutomationPlatform } from "@/lib/meta/automations";
import { listMetaAccounts } from "@/lib/meta/client";
import { MetaEmpty, MetaStateView } from "@/lib/meta/components/states";
import { useMetaResource } from "@/lib/meta/hooks";
import { LinkButton } from "@/lib/ui";

import { AwayMessageForm } from "./away-message-form";
import { AUTOMATION_TYPES } from "./registry";

/** Not a comment automation: one per organization, and it needs no Meta account. */
const AWAY = {
  id: "away_message",
  title: "Away message",
  description:
    "When a customer writes outside your working hours, they get an automatic reply.",
  icon: Moon,
};
const CHOICES = [...AUTOMATION_TYPES, AWAY];

/** Pick what the automation does, then fill in that type's form. */
export function NewAutomation({
  tenantId,
  preferredPlatform,
}: {
  tenantId: string;
  preferredPlatform?: AutomationPlatform;
}) {
  const [typeId, setTypeId] = useState<string>(AUTOMATION_TYPES[0].id);
  const away = typeId === AWAY.id;
  const type =
    AUTOMATION_TYPES.find((item) => item.id === typeId) ?? AUTOMATION_TYPES[0];
  const { state, reload } = useMetaResource(
    () => listMetaAccounts(tenantId),
    tenantId,
  );
  const home = `/app/${tenantId}`;

  return (
    <MetaStateView state={state} onRetry={reload} homeHref={home}>
      {(all) => {
        const accounts = all.filter((account) =>
          (type.channels as string[]).includes(account.platform),
        );
        return (
          <div className="flex flex-col gap-4">
            <Card>
              <CardHeader>
                <CardTitle>
                  <h2
                    data-slot="step-title"
                    className="m-0 text-base font-semibold"
                  >
                    1. What should it do?
                  </h2>
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div
                  role="radiogroup"
                  aria-label="Automation type"
                  className="grid gap-2 sm:grid-cols-2"
                >
                  {CHOICES.map((item) => (
                    <label
                      key={item.id}
                      data-slot="choice"
                      className="relative m-0 flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3 has-[:checked]:border-[var(--accent)] has-[:checked]:bg-[var(--accent-soft)]"
                    >
                      <input
                        type="radio"
                        name="automation_type"
                        data-slot="choice-radio"
                        className="mt-1 accent-[var(--accent)]"
                        checked={item.id === (away ? AWAY.id : type.id)}
                        onChange={() => setTypeId(item.id)}
                      />
                      <item.icon
                        aria-hidden="true"
                        className="mt-0.5 size-5 shrink-0 text-[var(--accent)]"
                      />
                      <span>
                        <span className="block font-medium">{item.title}</span>
                        <span className="block text-xs text-muted-foreground">
                          {item.description}
                        </span>
                      </span>
                    </label>
                  ))}
                </div>
              </CardContent>
            </Card>
            {away ? (
              <AwayMessageForm tenantId={tenantId} canManage />
            ) : accounts.length === 0 ? (
              <MetaEmpty
                testId="automation-no-accounts"
                message="Connect a Facebook Page or an Instagram account first."
                action={
                  <LinkButton href={`${home}/channels`}>
                    Open Channels
                  </LinkButton>
                }
              />
            ) : (
              <type.Form
                key={type.id}
                tenantId={tenantId}
                accounts={accounts}
                preferredPlatform={preferredPlatform}
              />
            )}
          </div>
        );
      }}
    </MetaStateView>
  );
}
