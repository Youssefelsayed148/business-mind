"use client";

import Link from "next/link";
import { Fragment } from "react";
import { MoreHorizontal } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Switch } from "@/components/ui/switch";
import type { Automation } from "@/lib/meta/automations";
import { StatusBadge } from "@/lib/ui";

import { automationType } from "./registry";
import { PLATFORM_LABEL, PlatformIcon } from "./platform-tag";

/**
 * One automation at a glance: channel, name, account, what triggers it, how often it sent,
 * and the on/off switch. The name opens its page.
 */
export function AutomationCard({
  tenantId,
  automation,
  canManage,
  busy,
  onToggle,
  onCopy,
}: {
  tenantId: string;
  automation: Automation;
  canManage: boolean;
  busy: boolean;
  onToggle: () => void;
  onCopy: () => void;
}) {
  const href = `/app/${tenantId}/automations/${automation.id}`;
  const type = automationType(automation.kind);
  const keywords = automation.keywords.map((item) => item.keyword);
  const { sent, triggers, failed } = automation.stats;
  return (
    <Card className="h-full">
      <CardContent className="flex flex-1 flex-col gap-3">
        <div className="flex items-start gap-3">
          <PlatformIcon platform={automation.platform} />
          <div className="min-w-0 flex-1">
            <h2
              data-slot="automation-card-name"
              className="m-0 text-base leading-snug font-semibold [overflow-wrap:anywhere]"
            >
              <Link
                href={href}
                dir="auto"
                data-slot="automation-card-link"
                className="text-foreground hover:underline"
              >
                {automation.name}
              </Link>
            </h2>
            <p
              data-slot="automation-card-account"
              className="m-0 truncate text-xs text-muted-foreground"
            >
              {PLATFORM_LABEL[automation.platform] ?? automation.platform} ·{" "}
              <bdi>{automation.account_name}</bdi>
            </p>
          </div>
          <StatusBadge value={automation.status} />
        </div>
        <p
          data-slot="automation-card-summary"
          className="m-0 text-muted-foreground"
        >
          {type.title}
          {automation.target_scope === "specific_post"
            ? " on one post"
            : " on any post"}
        </p>
        {keywords.length ? (
          <p
            data-slot="automation-card-keywords"
            className="m-0 flex flex-wrap items-center gap-1"
          >
            <span className="me-1 text-xs text-muted-foreground">Keywords</span>
            {keywords.map((keyword, index) => (
              <Fragment key={keyword}>
                {/* Read aloud and copied as "price, cost". */}
                {index > 0 && <span className="sr-only">, </span>}
                <Badge variant="secondary">
                  <bdi>{keyword}</bdi>
                </Badge>
              </Fragment>
            ))}
          </p>
        ) : (
          <p
            data-slot="automation-card-keywords"
            className="m-0 text-xs text-[var(--warning)]"
          >
            No keywords yet, so no comment starts it.
          </p>
        )}
        <p data-slot="automation-card-stats" className="m-0 mt-auto">
          <strong className="text-lg tabular-nums">
            {sent} / {triggers}
          </strong>{" "}
          <span className="text-xs text-muted-foreground">
            sent / matched comments, all time
          </span>
          {failed > 0 && (
            <span className="ms-2 text-xs text-[var(--danger)]">
              {failed} failed
            </span>
          )}
        </p>
      </CardContent>
      {canManage && (
        <CardFooter className="justify-between gap-2">
          <span className="flex items-center gap-2 text-xs text-muted-foreground">
            <label
              data-slot="automation-toggle"
              data-testid={`automation-toggle-${automation.id}`}
              className="relative m-0 inline-flex cursor-pointer items-center"
            >
              <span className="sr-only">
                {automation.enabled ? "Turn off" : "Turn on"}
              </span>
              <Switch
                checked={automation.enabled}
                disabled={busy}
                onCheckedChange={onToggle}
                aria-label={`Run ${automation.name}`}
              />
            </label>
            <span aria-hidden="true">{automation.enabled ? "On" : "Off"}</span>
          </span>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label={`More actions for ${automation.name}`}
              >
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-40">
              <DropdownMenuItem asChild>
                <Link href={href}>Open</Link>
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={onCopy}>Make a copy</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </CardFooter>
      )}
    </Card>
  );
}
