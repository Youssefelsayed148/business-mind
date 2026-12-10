"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import {
  Button,
  Card,
  ConfirmAction,
  DataTable,
  Field,
  Notice,
  StatCard,
  StatusBadge,
} from "../../ui";
import {
  SIMULATION_BLOCKERS,
  addAutomationKeyword,
  automationConflicts,
  automationLog,
  cloneAutomation,
  createAutomation,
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
import { listMetaAccounts } from "../client";
import { useMetaResource } from "../hooks";
import type { MetaAccount } from "../types";
import {
  AutomationCommentOutcomes,
  InstagramAutomationSettings,
} from "./instagram-automation";
import { MetaStateView } from "./states";

const PLATFORM_LABEL: Record<string, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
};

function errorText(caught: unknown): string {
  return caught instanceof Error && caught.message
    ? caught.message
    : "The change could not be saved.";
}

interface ListData {
  automations: Automation[];
  conflicts: AutomationConflict[];
  accounts: MetaAccount[];
}

/**
 * Native comment-to-DM automations of a tenant (D4a): one list for Facebook and Instagram,
 * with conflicts and, for Managers and up, a short create form. Each row opens its page.
 */
export function NativeAutomationsList({
  tenantId,
  canManage,
  initialPlatform = "all",
}: {
  tenantId: string;
  canManage: boolean;
  /** Platform tab shown first (D5c: the Instagram pages open on Instagram). */
  initialPlatform?: "all" | "facebook" | "instagram";
}) {
  const router = useRouter();
  const [platform, setPlatform] = useState<"all" | "facebook" | "instagram">(
    initialPlatform,
  );
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const { state, reload } = useMetaResource<ListData>(async () => {
    const [automations, conflicts, accounts] = await Promise.all([
      listAutomations(tenantId),
      automationConflicts(tenantId),
      canManage ? listMetaAccounts(tenantId) : Promise.resolve([]),
    ]);
    return { automations, conflicts, accounts };
  }, `${tenantId}:${canManage}`);
  const home = `/app/${tenantId}`;

  async function toggle(row: Automation) {
    setError(null);
    try {
      await setAutomationEnabled(tenantId, row.id, !row.enabled);
      reload();
    } catch (caught) {
      setError(errorText(caught));
    }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    setCreating(true);
    try {
      const created = await createAutomation(tenantId, {
        account_id: String(form.get("account_id") ?? ""),
        name: String(form.get("name") ?? "").trim(),
        message_template: String(form.get("message_template") ?? ""),
        keywords: String(form.get("keywords") ?? "")
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
      });
      router.push(`/app/${tenantId}/automations/${created.id}`);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setCreating(false);
    }
  }

  return (
    <div data-testid="native-automations">
      {error && <Notice message={error} tone="error" scope="item" />}
      <MetaStateView state={state} onRetry={reload} homeHref={home}>
        {(data) => {
          const rows = data.automations.filter(
            (row) => platform === "all" || row.platform === platform,
          );
          const accounts = data.accounts.filter(
            (account) =>
              account.platform === "facebook" ||
              account.platform === "instagram",
          );
          return (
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
                          {conflict.automations
                            .map((a) => a.name)
                            .join(" and ")}
                        </span>
                        : {conflict.keywords.join(", ")}
                        {conflict.live ? " (both on)" : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="section-tabs" role="group" aria-label="Platform">
                {(["all", "facebook", "instagram"] as const).map((value) => (
                  <Button
                    key={value}
                    variant={platform === value ? "primary" : "quiet"}
                    aria-pressed={platform === value}
                    onClick={() => setPlatform(value)}
                  >
                    {value === "all" ? "All" : PLATFORM_LABEL[value]}
                  </Button>
                ))}
              </div>
              <DataTable
                caption="Comment automations"
                data-testid="automation-list"
                rows={rows}
                rowKey={(row) => row.id}
                empty={<p>No comment automations yet.</p>}
                columns={[
                  {
                    key: "name",
                    header: "Automation",
                    cell: (row) => (
                      <Link
                        href={`/app/${tenantId}/automations/${row.id}`}
                        dir="auto"
                      >
                        {row.name}
                      </Link>
                    ),
                  },
                  {
                    key: "platform",
                    header: "Channel",
                    cell: (row) => PLATFORM_LABEL[row.platform] ?? row.platform,
                  },
                  {
                    key: "account",
                    header: "Page or account",
                    cell: (row) => <span dir="auto">{row.account_name}</span>,
                  },
                  {
                    key: "keywords",
                    header: "Keywords",
                    cell: (row) =>
                      row.keywords.map((k) => k.keyword).join(", ") || "None",
                  },
                  {
                    key: "sent",
                    header: "Sent",
                    cell: (row) => `${row.stats.sent} / ${row.stats.triggers}`,
                  },
                  {
                    key: "status",
                    header: "Status",
                    cell: (row) => <StatusBadge value={row.status} />,
                  },
                  ...(canManage
                    ? [
                        {
                          key: "toggle",
                          header: "On or off",
                          cell: (row: Automation) => (
                            <Button
                              variant="quiet"
                              data-testid={`automation-toggle-${row.id}`}
                              onClick={() => toggle(row)}
                            >
                              {row.enabled ? "Turn off" : "Turn on"}
                            </Button>
                          ),
                        },
                      ]
                    : []),
                ]}
              />
              {canManage && accounts.length > 0 && (
                <Card title="New comment automation">
                  <form onSubmit={create} data-testid="automation-create">
                    <Field label="Page or account" required>
                      {(control) => (
                        <select name="account_id" {...control}>
                          {accounts.map((account) => (
                            <option key={account.id} value={account.id}>
                              {PLATFORM_LABEL[account.platform]}:{" "}
                              {account.display_name}
                            </option>
                          ))}
                        </select>
                      )}
                    </Field>
                    <Field label="Name" required>
                      {(control) => (
                        <input
                          name="name"
                          required
                          maxLength={255}
                          {...control}
                        />
                      )}
                    </Field>
                    <Field
                      label="Keywords"
                      hint="Separate keywords with commas, for example: price, menu"
                    >
                      {(control) => <input name="keywords" {...control} />}
                    </Field>
                    <Field
                      label="Private message"
                      hint="You can use {{username}}, {{keyword}} and {{link}}."
                    >
                      {(control) => (
                        <textarea
                          name="message_template"
                          maxLength={1000}
                          {...control}
                        />
                      )}
                    </Field>
                    <Button type="submit" disabled={creating}>
                      Create as draft
                    </Button>
                  </form>
                </Card>
              )}
            </>
          );
        }}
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
    <div data-testid="automation-detail">
      <p>
        <Link href={list}>Back to automations</Link>
      </p>
      {error && <Notice message={error} tone="error" scope="item" />}
      <MetaStateView state={state} onRetry={reload} homeHref={list}>
        {({ automation, log }) => (
          <>
            <header className="section-heading">
              <h2 dir="auto">{automation.name}</h2>
              <StatusBadge value={automation.status} />
            </header>
            <p>
              {PLATFORM_LABEL[automation.platform]} ·{" "}
              <span dir="auto">{automation.account_name}</span> ·{" "}
              {automation.target_scope === "any_post"
                ? "Any post"
                : `Post ${automation.target_post_label || automation.target_post_id}`}
            </p>
            <div className="stat-grid" data-testid="automation-stats">
              <StatCard
                label="Comments matched"
                value={automation.stats.triggers}
              />
              <StatCard label="Messages sent" value={automation.stats.sent} />
              <StatCard label="Failed" value={automation.stats.failed} />
              <StatCard
                label="In cooldown"
                value={automation.comments.cooldown ?? 0}
              />
            </div>
            {canManage && (
              <div className="action-row">
                <Button
                  data-testid="automation-enable"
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
                </Button>
                <Button
                  variant="quiet"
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
                </Button>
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
            <AutomationCommentOutcomes comments={automation.comments ?? {}} />
            {automation.platform === "instagram" && (
              <InstagramAutomationSettings
                tenantId={tenantId}
                automation={automation}
                canManage={canManage}
                onSaved={reload}
              />
            )}
            <Card title="Private message">
              <p dir="auto" data-testid="automation-template">
                {automation.message_template || "No message yet."}
              </p>
            </Card>
            <Card title="Keywords">
              <ul data-testid="automation-keywords">
                {automation.keywords.map((keyword) => (
                  <li key={keyword.id}>
                    <span dir="auto">{keyword.keyword}</span>
                    {canManage && (
                      <Button
                        variant="quiet"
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
                        Remove
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
              {canManage && (
                <form
                  onSubmit={addKeyword}
                  data-testid="automation-keyword-add"
                >
                  <Field label="New keyword">
                    {(control) => (
                      <input name="keyword" maxLength={255} {...control} />
                    )}
                  </Field>
                  <Button type="submit">Add keyword</Button>
                </form>
              )}
            </Card>
            <Card title="Test a comment">
              <p>Nothing is sent: this only shows what would happen.</p>
              <form onSubmit={simulate} data-testid="automation-simulate">
                <Field label="Comment" required>
                  {(control) => (
                    <input
                      name="comment_text"
                      required
                      maxLength={2000}
                      {...control}
                    />
                  )}
                </Field>
                <Field label="Commenter name">
                  {(control) => (
                    <input name="username" maxLength={120} {...control} />
                  )}
                </Field>
                <Button type="submit">Test</Button>
              </form>
              {simulation && (
                <div data-testid="automation-simulation" role="status">
                  {simulation.matched ? (
                    <p>
                      Matches keyword{" "}
                      <strong dir="auto">{simulation.matched_keyword}</strong>.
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
                    cell: (row) => row.action.replace(/_/g, " "),
                  },
                ]}
              />
            </Card>
          </>
        )}
      </MetaStateView>
    </div>
  );
}
