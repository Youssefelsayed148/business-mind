"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { X } from "lucide-react";

import {
  AutomationGrid,
  type AutomationFilters,
} from "@/components/app/automations/automation-grid";
import { BackLink } from "@/components/app/automations/back-link";
import {
  PLATFORM_LABEL,
  PlatformIcon,
} from "@/components/app/automations/platform-tag";
import { Button as ShadcnButton } from "@/components/ui/button";
import { Card as ShadcnCard, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

import { commentTriggerSummary } from "../../automation-message";
import {
  Card,
  ConfirmAction,
  DataTable,
  Field,
  Notice,
  StatCard,
  StatusBadge,
} from "../../ui";
import {
  LOG_ACTIONS,
  SIMULATION_BLOCKERS,
  addAutomationKeyword,
  automationConflicts,
  automationLog,
  cloneAutomation,
  deleteAutomation,
  getAutomation,
  listAutomations,
  removeAutomationKeyword,
  setAutomationEnabled,
  simulateAutomation,
  type Automation,
  type AutomationConflict,
  type AutomationDetail,
  type AutomationLogEntry,
  type AutomationSimulation,
} from "../automations";
import { useMetaResource } from "../hooks";
import {
  AutomationCommentOutcomes,
  InstagramAutomationSettings,
} from "./instagram-automation";
import { MetaStateView } from "./states";

function errorText(caught: unknown): string {
  return caught instanceof Error && caught.message
    ? caught.message
    : "The change could not be saved.";
}

interface ListData {
  automations: Automation[];
  conflicts: AutomationConflict[];
}

/**
 * Native comment-to-DM automations of a tenant (D4a): cards for Facebook and Instagram, with
 * conflicts, search and filters. Managers and up switch them on or off, copy them and start a
 * new one on its own page. Each card opens its automation.
 */
export function NativeAutomationsList({
  tenantId,
  canManage,
  initialPlatform = "all",
}: {
  tenantId: string;
  canManage: boolean;
  /** Platform filter shown first (D5c: the Instagram pages open on Instagram). */
  initialPlatform?: "all" | "facebook" | "instagram";
}) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [filters, setFilters] = useState<AutomationFilters>({
    platform: initialPlatform,
    state: "any",
    query: "",
  });
  const { state, reload } = useMetaResource<ListData>(async () => {
    const [automations, conflicts] = await Promise.all([
      listAutomations(tenantId),
      automationConflicts(tenantId),
    ]);
    return { automations, conflicts };
  }, tenantId);
  const home = `/app/${tenantId}`;

  async function toggle(row: Automation) {
    setError(null);
    setBusyId(row.id);
    try {
      await setAutomationEnabled(tenantId, row.id, !row.enabled);
      reload();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusyId(null);
    }
  }

  async function copy(row: Automation) {
    setError(null);
    try {
      const created = await cloneAutomation(tenantId, row.id);
      router.push(`${home}/automations/${created.id}`);
    } catch (caught) {
      setError(errorText(caught));
    }
  }

  return (
    <div data-testid="native-automations">
      {error && <Notice message={error} tone="error" scope="item" />}
      <MetaStateView state={state} onRetry={reload} homeHref={home}>
        {(data) => (
          <>
            {data.conflicts.length > 0 && (
              <div data-testid="automation-conflicts">
                <Notice
                  message={`${data.conflicts.length} automation pair(s) share keywords on the same account. Only the older one answers a matching comment.`}
                  scope="item"
                />
                <ul>
                  {data.conflicts.map((conflict) => (
                    <li key={conflict.automations.map((a) => a.id).join(":")}>
                      <span dir="auto">
                        {conflict.automations.map((a) => a.name).join(" and ")}
                      </span>
                      : {conflict.keywords.join(", ")}
                      {conflict.live ? " (both on)" : ""}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <AutomationGrid
              tenantId={tenantId}
              automations={data.automations}
              initialPlatform={initialPlatform}
              filters={filters}
              onFiltersChange={setFilters}
              canManage={canManage}
              busyId={busyId}
              onToggle={toggle}
              onCopy={copy}
            />
          </>
        )}
      </MetaStateView>
    </div>
  );
}

interface DetailData {
  automation: AutomationDetail;
  log: AutomationLogEntry[];
}

/** One automation: stats, keywords, simulate, on/off, run log (D4a). */
export function AutomationDetailView({
  tenantId,
  automationId,
  canManage,
  canDelete,
}: {
  tenantId: string;
  automationId: string;
  canManage: boolean;
  canDelete: boolean;
}) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [simulation, setSimulation] = useState<AutomationSimulation | null>(
    null,
  );
  const { state, reload } = useMetaResource<DetailData>(async () => {
    const [automation, log] = await Promise.all([
      getAutomation(tenantId, automationId),
      automationLog(tenantId, automationId, 20),
    ]);
    return { automation, log };
  }, `${tenantId}:${automationId}`);
  const list = `/app/${tenantId}/automations`;

  async function run(action: () => Promise<unknown>) {
    setError(null);
    try {
      await action();
      reload();
    } catch (caught) {
      setError(errorText(caught));
    }
  }

  async function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    try {
      setSimulation(
        await simulateAutomation(tenantId, automationId, {
          comment_text: String(form.get("comment_text") ?? ""),
          username: String(form.get("username") ?? "") || undefined,
        }),
      );
    } catch (caught) {
      setError(errorText(caught));
    }
  }

  async function addKeyword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const target = event.currentTarget;
    const keyword = String(new FormData(target).get("keyword") ?? "").trim();
    if (!keyword) return;
    await run(() => addAutomationKeyword(tenantId, automationId, keyword));
    target.reset();
  }

  return (
    <div data-testid="automation-detail" className="flex flex-col gap-4">
      <BackLink href={list} />
      {error && <Notice message={error} tone="error" scope="item" />}
      <MetaStateView state={state} onRetry={reload} homeHref={list}>
        {({ automation, log }) => (
          <div className="flex flex-col gap-4">
            <ShadcnCard>
              <CardContent className="flex flex-wrap items-start gap-3">
                <PlatformIcon platform={automation.platform} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2
                      data-slot="detail-name"
                      dir="auto"
                      className="m-0 text-lg font-semibold [overflow-wrap:anywhere]"
                    >
                      {automation.name}
                    </h2>
                    <StatusBadge value={automation.status} />
                  </div>
                  <p
                    data-slot="detail-where"
                    className="m-0 text-xs text-muted-foreground"
                  >
                    {PLATFORM_LABEL[automation.platform]} ·{" "}
                    <bdi>{automation.account_name}</bdi> ·{" "}
                    {automation.target_scope === "any_post"
                      ? "Any post"
                      : `Post ${automation.target_post_label || automation.target_post_id}`}
                  </p>
                  <p data-slot="detail-summary" className="m-0 mt-2">
                    {commentTriggerSummary(
                      automation.match_type,
                      automation.keywords.map((item) => item.keyword),
                    )}
                  </p>
                </div>
                {canManage && (
                  <div className="flex flex-wrap items-center gap-2">
                    <ShadcnButton
                      type="button"
                      data-testid="automation-enable"
                      variant={automation.enabled ? "outline" : "default"}
                      onClick={() =>
                        run(() =>
                          setAutomationEnabled(
                            tenantId,
                            automationId,
                            !automation.enabled,
                          ),
                        )
                      }
                    >
                      {automation.enabled ? "Turn off" : "Turn on"}
                    </ShadcnButton>
                    <ShadcnButton
                      type="button"
                      variant="ghost"
                      onClick={async () => {
                        setError(null);
                        try {
                          const copy = await cloneAutomation(
                            tenantId,
                            automationId,
                          );
                          router.push(`${list}/${copy.id}`);
                        } catch (caught) {
                          setError(errorText(caught));
                        }
                      }}
                    >
                      Make a copy
                    </ShadcnButton>
                    {canDelete && (
                      <ConfirmAction
                        title="Delete this automation?"
                        description="Its keywords go too. Received comments and the run log stay."
                        confirmLabel="Delete"
                        onConfirm={async () => {
                          setError(null);
                          try {
                            await deleteAutomation(tenantId, automationId);
                            router.push(list);
                          } catch (caught) {
                            setError(errorText(caught));
                          }
                        }}
                      >
                        Delete
                      </ConfirmAction>
                    )}
                  </div>
                )}
              </CardContent>
            </ShadcnCard>
            <div
              className="stat-grid my-0!"
              data-testid="automation-stats"
            >
              <StatCard
                label="Comments matched"
                value={automation.stats.triggers}
                hint="All time."
              />
              <StatCard
                label="Messages sent"
                value={automation.stats.sent}
                hint="Private messages, all time."
              />
              <StatCard
                label="Failed"
                value={automation.stats.failed}
                hint="Could not be sent, all time."
              />
              <StatCard
                label="In cooldown"
                value={automation.comments.cooldown ?? 0}
                hint="Repeat comments held back."
              />
            </div>
            <div className="grid items-start gap-4 lg:grid-cols-2">
              <div className="flex min-w-0 flex-col gap-4">
                <Card title="Private message">
                  <p
                    dir="auto"
                    data-slot="detail-message"
                    data-testid="automation-template"
                    className="m-0 rounded-2xl bg-[var(--accent-soft)] px-3 py-2 whitespace-pre-wrap [overflow-wrap:anywhere]"
                  >
                    {automation.message_template || "No message yet."}
                  </p>
                </Card>
                <Card title="Keywords">
                  <ul
                    data-testid="automation-keywords"
                    data-slot="detail-keywords"
                    className="m-0 mb-3 flex list-none flex-wrap gap-2 p-0"
                  >
                    {automation.keywords.map((keyword) => (
                      <li
                        key={keyword.id}
                        data-slot="detail-keyword"
                        className="m-0 inline-flex items-center gap-1 rounded-full border border-border py-0.5 ps-3 pe-1"
                      >
                        <span dir="auto">{keyword.keyword}</span>
                        {canManage ? (
                          <ShadcnButton
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            aria-label={`Remove ${keyword.keyword}`}
                            onClick={() =>
                              run(() =>
                                removeAutomationKeyword(
                                  tenantId,
                                  automationId,
                                  keyword.id,
                                ),
                              )
                            }
                          >
                            <X />
                          </ShadcnButton>
                        ) : (
                          <span className="pe-2" />
                        )}
                      </li>
                    ))}
                  </ul>
                  {canManage && (
                    <form
                      onSubmit={addKeyword}
                      data-testid="automation-keyword-add"
                      className="flex-row! flex-wrap items-end gap-2!"
                    >
                      <Field label="New keyword" className="min-w-40 flex-1">
                        {(control) => (
                          <Input name="keyword" maxLength={255} {...control} />
                        )}
                      </Field>
                      <ShadcnButton type="submit" variant="outline">
                        Add keyword
                      </ShadcnButton>
                    </form>
                  )}
                </Card>
              </div>
              <div className="flex min-w-0 flex-col gap-4">
                <Card title="Test a comment">
                  <p>Nothing is sent: this only shows what would happen.</p>
                  <form
                    onSubmit={simulate}
                    data-testid="automation-simulate"
                    className="flex flex-col gap-2"
                  >
                    <Field label="Comment" required>
                      {(control) => (
                        <Input
                          name="comment_text"
                          required
                          maxLength={2000}
                          {...control}
                        />
                      )}
                    </Field>
                    <Field label="Commenter name">
                      {(control) => (
                        <Input name="username" maxLength={120} {...control} />
                      )}
                    </Field>
                    <ShadcnButton
                      type="submit"
                      variant="outline"
                      className="self-start"
                    >
                      Test
                    </ShadcnButton>
                  </form>
                  {simulation && (
                    <div data-testid="automation-simulation" role="status">
                      {simulation.matched ? (
                        <p>
                          Matches keyword{" "}
                          <strong dir="auto">
                            {simulation.matched_keyword}
                          </strong>
                          .
                        </p>
                      ) : (
                        <p>No keyword matches.</p>
                      )}
                      {simulation.rendered_message && (
                        <blockquote dir="auto">
                          {simulation.rendered_message}
                        </blockquote>
                      )}
                      {simulation.blocked_by
                        .filter((reason) => reason !== "no_keyword_match")
                        .map((reason) => (
                          <p key={reason}>
                            {SIMULATION_BLOCKERS[reason] ?? reason}
                          </p>
                        ))}
                    </div>
                  )}
                </Card>
                <AutomationCommentOutcomes
                  comments={automation.comments ?? {}}
                />
              </div>
            </div>
            {automation.platform === "instagram" && (
              <InstagramAutomationSettings
                tenantId={tenantId}
                automation={automation}
                canManage={canManage}
                onSaved={reload}
              />
            )}
            <Card title="Run log">
              <DataTable
                caption="Run log"
                data-testid="automation-log"
                rows={log}
                rowKey={(row) => row.id}
                empty={<p>Nothing has run yet.</p>}
                columns={[
                  {
                    key: "when",
                    header: "When",
                    cell: (row) => new Date(row.created_at).toLocaleString(),
                  },
                  {
                    key: "action",
                    header: "What happened",
                    cell: (row) =>
                      LOG_ACTIONS[row.action] ?? row.action.replace(/_/g, " "),
                  },
                ]}
              />
            </Card>
          </div>
        )}
      </MetaStateView>
    </div>
  );
}
