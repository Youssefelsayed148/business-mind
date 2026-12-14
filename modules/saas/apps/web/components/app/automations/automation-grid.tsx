"use client";

import { Plus, Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Automation, AutomationPlatform } from "@/lib/meta/automations";
import { Empty, LinkButton } from "@/lib/ui";

import { AutomationCard } from "./automation-card";
import { PLATFORM_LABEL } from "./platform-tag";

type PlatformFilter = "all" | AutomationPlatform;
type StateFilter = "any" | "on" | "off";

export interface AutomationFilters {
  platform: PlatformFilter;
  state: StateFilter;
  query: string;
}

const PLATFORMS: PlatformFilter[] = ["all", "facebook", "instagram"];
const STATES: { value: StateFilter; label: string }[] = [
  { value: "any", label: "On and off" },
  { value: "on", label: "On" },
  { value: "off", label: "Off" },
];

function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      data-slot="segmented"
      className="inline-flex gap-0.5 rounded-lg border border-border p-0.5"
    >
      {options.map((option) => (
        <Button
          key={option.value}
          type="button"
          size="sm"
          variant={value === option.value ? "secondary" : "ghost"}
          aria-pressed={value === option.value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </div>
  );
}

/** Automations as cards, with search, channel and on/off filters. */
export function AutomationGrid({
  tenantId,
  automations,
  initialPlatform,
  filters,
  onFiltersChange,
  canManage,
  busyId,
  onToggle,
  onCopy,
}: {
  tenantId: string;
  automations: Automation[];
  initialPlatform: PlatformFilter;
  /** Held by the caller, so a reload after a change keeps what was picked. */
  filters: AutomationFilters;
  onFiltersChange: (filters: AutomationFilters) => void;
  canManage: boolean;
  /** The automation whose switch is being saved. */
  busyId: string | null;
  onToggle: (automation: Automation) => void;
  onCopy: (automation: Automation) => void;
}) {
  const { platform, state: shownState, query } = filters;
  const change = (next: Partial<AutomationFilters>) =>
    onFiltersChange({ ...filters, ...next });

  const needle = query.trim().toLowerCase();
  const rows = automations.filter(
    (row) =>
      (platform === "all" || row.platform === platform) &&
      (shownState === "any" || row.enabled === (shownState === "on")) &&
      (!needle ||
        [row.name, row.account_name, ...row.keywords.map((k) => k.keyword)]
          .join("\n")
          .toLowerCase()
          .includes(needle)),
  );
  const create =
    `/app/${tenantId}/automations/new` +
    (initialPlatform === "all" ? "" : `?platform=${initialPlatform}`);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="relative min-w-52 flex-1">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute start-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            type="search"
            aria-label="Search automations"
            placeholder="Search name, account or keyword"
            className="h-9 ps-8"
            value={query}
            onChange={(event) => change({ query: event.target.value })}
          />
        </span>
        <Segmented
          label="Platform"
          value={platform}
          onChange={(value) => change({ platform: value })}
          options={PLATFORMS.map((value) => ({
            value,
            label: value === "all" ? "All" : PLATFORM_LABEL[value],
          }))}
        />
        <Segmented
          label="On or off"
          value={shownState}
          onChange={(value) => change({ state: value })}
          options={STATES}
        />
        {canManage && (
          <LinkButton variant="primary" href={create}>
            <Plus aria-hidden="true" className="size-4" />
            New automation
          </LinkButton>
        )}
      </div>
      <p
        data-slot="grid-count"
        role="status"
        className="m-0 text-xs text-muted-foreground"
      >
        Showing {rows.length} of {automations.length} comment automations
      </p>
      <div data-testid="automation-list">
        {rows.length === 0 ? (
          <Empty>
            {automations.length === 0
              ? "No comment automations yet."
              : "No automations match these filters."}
          </Empty>
        ) : (
          <ul
            aria-label="Comment automations"
            data-slot="automation-grid"
            className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(min(100%,19rem),1fr))] gap-3 p-0"
          >
            {rows.map((row) => (
              <li key={row.id} data-slot="automation-item" className="m-0">
                <AutomationCard
                  tenantId={tenantId}
                  automation={row}
                  canManage={canManage}
                  busy={busyId === row.id}
                  onToggle={() => onToggle(row)}
                  onCopy={() => onCopy(row)}
                />
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
