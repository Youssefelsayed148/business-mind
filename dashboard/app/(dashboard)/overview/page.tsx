"use client";

import type { ComponentType } from "react";
import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CircleAlert, Megaphone, MousePointerClick, Send, UserRoundPlus } from "lucide-react";
import { ActivityFeed } from "@/components/activity/ActivityFeed";
import { DataState } from "@/components/ui/DataState";
import { LiveStatusDot } from "@/components/ui/LiveStatusDot";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { Skeleton } from "@/components/ui/Skeleton";
import { api } from "@/lib/api";
import type { OverviewStats } from "@/lib/types";

type Tone = "brand" | "violet" | "sky" | "emerald" | "red" | "neutral";

const toneStyles: Record<Tone, { chip: string; bar: string; text: string }> = {
  brand: { chip: "bg-brand-50 text-brand-600", bar: "bg-brand-600", text: "text-brand-700" },
  violet: { chip: "bg-violet-50 text-violet-600", bar: "bg-violet-500", text: "text-violet-700" },
  sky: { chip: "bg-sky-50 text-sky-600", bar: "bg-sky-500", text: "text-sky-700" },
  emerald: { chip: "bg-emerald-50 text-emerald-600", bar: "bg-emerald-500", text: "text-emerald-700" },
  red: { chip: "bg-red-50 text-red-600", bar: "bg-red-500", text: "text-red-600" },
  neutral: { chip: "bg-surface-3 text-muted", bar: "bg-line-strong", text: "text-muted" },
};

type Kpi = {
  key: keyof OverviewStats;
  label: string;
  icon: ComponentType<{ className?: string }>;
  href: string;
  tone: Tone;
  /* Optional ratio derived from today's real counts; shown as a thin meter with a caption. */
  ratio?: { value: number; caption: string } | null;
  footnote?: string;
};

function pct(part: number, whole: number) {
  if (!whole) return 0;
  return Math.min(100, Math.round((part / whole) * 1000) / 10);
}

function buildKpis(s: OverviewStats | null): Kpi[] {
  const triggers = s?.triggers_today ?? 0;
  const sent = s?.messages_sent_today ?? 0;
  const failed = s?.failed_messages_today ?? 0;
  const leads = s?.new_leads_today ?? 0;
  const attempts = sent + failed;
  return [
    { key: "active_campaigns", label: "Active campaigns", icon: Megaphone, href: "/campaigns", tone: "brand", footnote: "Listening for comments now" },
    { key: "triggers_today", label: "Triggers today", icon: MousePointerClick, href: "/logs", tone: "violet", footnote: "Keyword matches on comments" },
    {
      key: "messages_sent_today",
      label: "Messages sent",
      icon: Send,
      href: "/messages",
      tone: "sky",
      ratio: triggers ? { value: pct(sent, triggers), caption: "of triggers answered" } : null,
      footnote: triggers ? undefined : "No triggers yet today",
    },
    {
      key: "new_leads_today",
      label: "New leads",
      icon: UserRoundPlus,
      href: "/leads",
      tone: "emerald",
      ratio: triggers ? { value: pct(leads, triggers), caption: "of triggers became leads" } : null,
      footnote: triggers ? undefined : "No triggers yet today",
    },
    {
      key: "failed_messages_today",
      label: "Failed",
      icon: CircleAlert,
      href: "/messages",
      tone: failed > 0 ? "red" : "neutral",
      ratio: attempts ? { value: pct(failed, attempts), caption: "failure rate" } : null,
      footnote: failed > 0 ? undefined : "No failures today",
    },
  ];
}

export default function OverviewPage() {
  const [stats, setStats] = useState<OverviewStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get<OverviewStats>("/stats/overview")
      .then(setStats)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load overview"))
      .finally(() => setLoading(false));
  }, []);

  const failed = stats?.failed_messages_today ?? 0;

  return (
    <div className="grid gap-6">
      <PageHeader title="Overview" description="Campaign activity, delivery health and lead capture across your connected channels.">
        <span className="inline-flex h-8 items-center gap-2 rounded-md border border-line bg-white px-3 text-[12.5px] text-muted">
          <LiveStatusDot tone={failed > 0 ? "error" : "success"} label="System status" />
          {failed > 0 ? `${failed} failed today` : "All systems delivering"}
        </span>
      </PageHeader>
      <DataState error={error} />

      {/* KPI cards: tinted icon, the number, and a real ratio meter derived from today's counts. */}
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-5">
        {buildKpis(stats).map(({ key, label, icon: Icon, href, tone, ratio, footnote }, index) => {
          const value = stats?.[key] ?? 0;
          const t = toneStyles[tone];
          return (
            <Link
              key={key}
              href={href}
              style={{ animationDelay: `${index * 40}ms` }}
              className="group flex animate-fade-in flex-col rounded-xl border border-line bg-white p-4 transition-colors duration-100 last:col-span-2 hover:border-line-strong hover:bg-surface-2 xl:last:col-span-1"
            >
              <div className="flex items-start justify-between gap-3 sm:items-center">
                <div className="flex min-w-0 flex-col items-start gap-2 sm:flex-row sm:items-center sm:gap-2.5">
                  <span className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${t.chip}`}>
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <span className="text-[13px] font-medium leading-tight text-body">{label}</span>
                </div>
                <ArrowUpRight className="h-4 w-4 shrink-0 text-subtle opacity-0 transition-opacity group-hover:opacity-100" aria-hidden="true" />
              </div>

              {loading ? (
                <Skeleton className="mt-5 h-8 w-20" />
              ) : (
                <p className={`tabular mt-5 text-[30px] font-medium leading-none ${tone === "red" ? "text-red-600" : "text-ink"}`}>{value.toLocaleString()}</p>
              )}

              <div className="mt-auto pt-4">
                {!loading && ratio ? (
                  <>
                    <div className="h-1 overflow-hidden rounded-full bg-surface-3">
                      <div className={`h-full rounded-full ${t.bar} transition-[width] duration-700 ease-out`} style={{ width: `${Math.max(ratio.value, ratio.value > 0 ? 2 : 0)}%` }} />
                    </div>
                    <p className="mt-2 text-[12px] text-muted">
                      <span className={`tabular font-medium ${t.text}`}>{ratio.value}%</span> {ratio.caption}
                    </p>
                  </>
                ) : (
                  <p className="text-[12px] text-subtle">{loading ? " " : footnote}</p>
                )}
              </div>
            </Link>
          );
        })}
      </div>

      <Panel>
        <PanelHeader title="Activity" description="Recent automation events, newest first.">
          <Link href="/logs" className="inline-flex items-center gap-1 text-[13px] font-medium text-brand-600 hover:text-brand-700">
            All logs <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </PanelHeader>
        <ActivityFeed />
      </Panel>
    </div>
  );
}
