"use client";

import Link from "next/link";
import { useState, type FormEvent, type ReactNode } from "react";

import { manyFailureKind, manyRequest, type ManyScope } from "@/lib/many";
import { orgRoleSatisfies, type OrgRole } from "@/lib/org-role";
import { PageState } from "@/lib/page-state";
import { Button, DataTable, Empty, Field, Notice, StatusBadge } from "@/lib/ui";
import { useManyData } from "@/lib/use-many";

import {
  formatWhen,
  type AutomationLogEntry,
  type OrgAutomation,
  type OrgChannelAccount,
} from "./types";

const AUTO = "org-channels/automations";
const NAMES = { instagram: "Instagram", facebook: "Facebook", whatsapp: "WhatsApp" };
type Filter = OrgAutomation["platform"] | "all";

/** On or off through the route each channel already has (Instagram's is the W3/W4 scoped one). */
function toggleCall(a: OrgAutomation) {
  if (a.platform === "instagram")
    return { method: "POST" as const, path: `${AUTO}/instagram/${a.id}/${a.enabled ? "pause" : "activate"}` };
  if (a.platform === "facebook")
    return { method: "PATCH" as const, path: `facebook/campaigns/${a.id}`, body: { status: a.enabled ? "paused" : "active" } };
  return { method: "POST" as const, path: `whatsapp/campaigns/${a.id}/${a.enabled ? "pause" : "resume"}` };
}

/**
 * Unified Automations of one organization (W4): Instagram, Facebook and WhatsApp campaigns with
 * counts, a channel filter, on/off, a run log and a short Instagram create form. Admin and Owner
 * change things; everyone else reads. Many answers for this workspace only.
 */
export function AutomationsUnified({
  scope,
  tenantId,
  role,
  fallback,
  header,
}: {
  scope: ManyScope;
  tenantId: string;
  role: OrgRole | null;
  /** Shown while Many's organization-wide view is off (it answers 404). */
  fallback: ReactNode;
  header?: ReactNode;
}) {
  const canManage = orgRoleSatisfies(role, "admin");
  const [filter, setFilter] = useState<Filter>("all");
  const [note, setNote] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [logFor, setLogFor] = useState<string | null>(null);
  const [log, setLog] = useState<AutomationLogEntry[] | null>(null);
  const [creating, setCreating] = useState(false);

  const { data, status, reload } = useManyData<{
    rows: OrgAutomation[] | null;
    accounts: OrgChannelAccount[];
  }>(async () => {
    try {
      const [rows, accounts] = await Promise.all([
        manyRequest<OrgAutomation[]>(scope, "GET", AUTO),
        manyRequest<OrgChannelAccount[]>(scope, "GET", "org-channels/accounts"),
      ]);
      return { rows, accounts: accounts.filter((a) => a.platform === "instagram") };
    } catch (caught) {
      if (manyFailureKind(caught) === "not_available") return { rows: null, accounts: [] };
      throw caught;
    }
  }, tenantId);

  async function act(key: string, run: () => Promise<unknown>, done: string) {
    setBusy(key);
    try {
      await run();
      setNote({ tone: "info", text: done });
      reload();
    } catch (caught) {
      setNote({
        tone: "error",
        text: caught instanceof Error && caught.message ? caught.message : "That did not work.",
      });
    } finally {
      setBusy(null);
    }
  }

  async function openLog(a: OrgAutomation) {
    const key = `${a.platform}-${a.id}`;
    if (logFor === key) return setLogFor(null);
    setLogFor(key);
    setLog(null);
    try {
      setLog(await manyRequest<AutomationLogEntry[]>(scope, "GET", `${AUTO}/${a.platform}/${a.id}/log`));
    } catch {
      setLog([]);
    }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const f = new FormData(event.currentTarget);
    const keywords = String(f.get("keywords") ?? "").split(",").map((k) => k.trim()).filter(Boolean);
    await act("create", () =>
      manyRequest(scope, "POST", `${AUTO}/instagram`, {
        instagram_account_id: f.get("account"),
        name: f.get("name"),
        message_template: f.get("message"),
        link_url: f.get("link") || null,
        keywords,
      }),
      "Automation created as a draft. Turn it on when it is ready.",
    );
    setCreating(false);
  }

  if (data && data.rows === null) return <>{fallback}</>;
  const shown = (data?.rows ?? []).filter((r) => filter === "all" || r.platform === filter);
  const options: Filter[] = ["all", "instagram", "facebook", "whatsapp"];

  return (
    <PageState status={status} homeHref={`/app/${tenantId}`}>
      {header}
      {data && (
        <div data-testid="automations-page">
          {note && <Notice message={note.text} tone={note.tone} scope="item" />}
          <div className="action-row">
            <p className="channel-filter" role="group" aria-label="Channel filter">
              {options.map((o) => (
                <button
                  key={o}
                  type="button"
                  className="channel-filter-chip"
                  aria-pressed={filter === o}
                  data-testid={`automations-filter-${o}`}
                  onClick={() => setFilter(o)}
                >
                  {o === "all" ? "All" : NAMES[o]}
                </button>
              ))}
            </p>
            {canManage && data.accounts.length > 0 && (
              <Button data-testid="new-automation" onClick={() => setCreating(!creating)}>
                New Instagram automation
              </Button>
            )}
          </div>
          {creating && (
            <form onSubmit={(e) => void create(e)} data-testid="create-automation-form">
              <Field label="Instagram account" required>
                {(c) => (
                  <select {...c} name="account" required>
                    {data.accounts.map((a) => (
                      <option key={a.id} value={a.id}>{a.name || a.id}</option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label="Name" required>
                {(c) => <input {...c} name="name" required maxLength={255} />}
              </Field>
              <Field label="Trigger words (comma separated)">
                {(c) => <input {...c} name="keywords" />}
              </Field>
              <Field label="Message" required>
                {(c) => <textarea {...c} name="message" required rows={3} />}
              </Field>
              <Field label="Link (optional)">
                {(c) => <input {...c} name="link" type="url" />}
              </Field>
              <Button type="submit" disabled={busy === "create"}>Create automation</Button>
            </form>
          )}
          {shown.length === 0 ? (
            <Empty>No automations here yet.</Empty>
          ) : (
            <DataTable
              caption="Automations"
              rows={shown}
              rowKey={(r) => `${r.platform}-${r.id}`}
              columns={[
                { key: "name", header: "Name", cell: (r) => <span dir="auto">{r.name}</span> },
                { key: "channel", header: "Channel", cell: (r) => NAMES[r.platform] },
                { key: "where", header: "Page, number or account", cell: (r) => <span dir="auto">{r.account_name ?? "Unknown"}</span> },
                { key: "status", header: "Status", cell: (r) => <StatusBadge value={r.status} /> },
                {
                  key: "counts",
                  header: "Triggers / sent / failed",
                  cell: (r) => `${r.triggers} / ${r.sent} / ${r.failed}`,
                },
                { key: "updated", header: "Updated", cell: (r) => formatWhen(r.updated_at) },
                {
                  key: "actions",
                  header: "Actions",
                  cell: (r) => {
                    const key = `${r.platform}-${r.id}`;
                    const call = toggleCall(r);
                    return (
                      <span className="mc-account-actions">
                        {canManage && r.status !== "completed" && r.status !== "cancelled" && (
                          <Button
                            variant="quiet"
                            data-testid={`toggle-${key}`}
                            disabled={busy === key}
                            onClick={() =>
                              void act(
                                key,
                                () => manyRequest(scope, call.method, call.path, "body" in call ? call.body : undefined),
                                r.enabled ? "Automation turned off." : "Automation turned on.",
                              )
                            }
                          >
                            {r.enabled ? "Turn off" : "Turn on"}
                          </Button>
                        )}
                        <Button variant="quiet" data-testid={`log-${key}`} onClick={() => void openLog(r)}>
                          Run log
                        </Button>
                        {r.platform !== "instagram" && (
                          <Link href={r.platform === "facebook" ? `/app/${tenantId}/facebook/campaigns` : `/app/${tenantId}/whatsapp/campaigns/${r.id}`}>
                            Edit
                          </Link>
                        )}
                      </span>
                    );
                  },
                },
              ]}
            />
          )}
          {logFor && (
            <section data-testid="automation-log" aria-label="Run log">
              <h2>Run log</h2>
              {log === null ? (
                <p className="muted">Loading…</p>
              ) : log.length === 0 ? (
                <Empty>No activity recorded yet.</Empty>
              ) : (
                <ul className="mc-list">
                  {log.map((e) => (
                    <li key={e.id}>
                      <strong>{e.action.replaceAll("_", " ")}</strong>{" "}
                      <span className="muted">{formatWhen(e.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
        </div>
      )}
    </PageState>
  );
}
