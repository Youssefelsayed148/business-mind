"use client";

import { Tag, tagColorFor } from "@/components/ui/Tag";
import { useEffect, useState } from "react";
import { DataState } from "@/components/ui/DataState";
import { EmptyState } from "@/components/ui/EmptyState";
import { Avatar } from "@/components/ui/Avatar";
import { FeedSkeleton } from "@/components/ui/Skeleton";
import { LiveStatusDot } from "@/components/ui/LiveStatusDot";
import type { ActivityLog } from "@/lib/types";
import { api } from "@/lib/api";
import { groupLogFlow } from "@/lib/logGrouping";
import {
  EventIcon,
  eventCategory,
  eventLabel,
  eventSeverity,
  formatExactTime,
  formatRelativeTime,
  severityStyles,
} from "@/lib/eventPresentation";

export function ActivityFeed() {
  const [logs, setLogs] = useState<ActivityLog[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({});

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const data = await api.get<ActivityLog[]>("/logs?limit=20");
        if (active) {
          setLogs(data);
          setError(null);
        }
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "Failed to load activity");
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    const interval = window.setInterval(load, 5000);
    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, []);

  return (
    <div className="grid gap-3">
      <div className="flex items-center gap-2 text-xs font-medium text-muted">
        <LiveStatusDot tone="info" label="Live activity polling" />
        Live · refreshes every 5s
      </div>
      <DataState loading={loading} error={error} />
      {loading ? <FeedSkeleton rows={4} /> : null}
      {!loading && !error && logs.length === 0 ? <EmptyState title="No activity yet" message="Events appear here as soon as a campaign is triggered." /> : null}
      <ol className="relative grid before:absolute before:bottom-4 before:left-[17px] before:top-4 before:w-px before:bg-line">
      {groupLogFlow(logs).map((group) => {
        const log = group.logs[0];
        const severity = eventSeverity(log.event_type, log.level);
        const styles = severityStyles[severity];
        const category = eventCategory(log.event_type);
        const expanded = openGroups[group.id];
        const displayTitle = group.kind === "group" ? group.title : eventLabel(log.event_type);
        return (
          <li key={group.id} className="group relative grid grid-cols-[36px_1fr] gap-3 rounded-lg py-3 pr-2 transition-colors duration-150 hover:bg-slate-50/80">
            <span className={`z-10 flex h-9 w-9 items-center justify-center rounded-full border border-line bg-white ring-4 ring-surface transition group-hover:ring-surface-2`}>
              <EventIcon eventType={log.event_type} className={`h-4 w-4 ${styles.icon}`} />
            </span>
            <div className="min-w-0 pt-0.5">
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-ink">{displayTitle}</span>
                  {group.logs.length > 1 ? <span className="rounded-full bg-slate-100 px-2 py-0.5 text-2xs font-medium text-slate-600">{group.logs.length} events</span> : null}
                  <span className={`rounded-md px-1.5 py-0.5 text-2xs font-medium capitalize ${styles.badge.replace(/border-\S+/g, "")}`}>{severity}</span>
                </div>
                <time className="tabular shrink-0 text-xs text-subtle" title={formatExactTime(log.created_at)} dateTime={log.created_at || undefined}>
                  {formatRelativeTime(log.created_at)}
                </time>
              </div>
              <p className="mt-0.5 text-sm leading-6 text-slate-600">{log.message}</p>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                <Avatar label={log.campaign || category} size="sm" />
                {log.campaign ? <span className="font-medium text-slate-700">{log.campaign}</span> : null}
                {log.campaign ? <span className="text-slate-300">•</span> : null}
                <Tag color={tagColorFor.eventCategory(category)}>{category}</Tag>
              </div>
              {group.logs.length > 1 ? (
                <button type="button" className="mt-2 text-xs font-medium text-brand-600 hover:text-brand-700" onClick={() => setOpenGroups({ ...openGroups, [group.id]: !expanded })}>
                  {expanded ? "Hide flow events" : "Show flow events"}
                </button>
              ) : null}
              {expanded ? (
                <div className="mt-3 grid gap-2 rounded-lg border border-line bg-slate-50 p-2.5">
                  {group.logs.map((child) => (
                    <div key={child.id} className="flex items-center gap-2 text-xs text-slate-600">
                      <EventIcon eventType={child.event_type} className="h-3.5 w-3.5" />
                      <span className="font-medium text-ink">{eventLabel(child.event_type)}</span>
                      <span className="text-subtle">{formatRelativeTime(child.created_at)}</span>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          </li>
        );
      })}
      </ol>
    </div>
  );
}
