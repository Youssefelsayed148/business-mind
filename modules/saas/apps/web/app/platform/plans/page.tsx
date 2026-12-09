"use client";

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import {
  Button,
  DataTable,
  Field,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";
import "@/app/staff-screens.css";

/** Plans and quotas (W7): one table over the existing audited endpoints. Numbers are placeholders. */
export default function PlansPage() {
  const [rows, setRows] = useState<api.PlatformTenantRow[] | null>(null);
  const [plans, setPlans] = useState<Record<string, Record<string, number>>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [plan, setPlan] = useState("free");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);

  const load = useCallback(async () => {
    try {
      const [tenants, quotas] = await Promise.all([
        api.platformTenants("limit=200"),
        api.platformQuotas(),
      ]);
      setRows(tenants.tenants);
      setPlans(quotas.plans);
      setError(null);
    } catch {
      setError("Could not load plans and usage.");
    }
  }, []);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    return () => clearTimeout(timer);
  }, [load]);

  async function save(row: api.PlatformTenantRow) {
    if (pending) return;
    setPending(true);
    setNotice(null);
    try {
      await api.platformAssignPlan(row.id, plan, reason.trim());
      setNotice(`Plan for ${row.name} updated to ${plan}. The change is in the audit log.`);
      setEditing(null);
      setReason("");
      await load();
    } catch {
      setError("Could not change the plan. Give a reason of at least three characters.");
    } finally {
      setPending(false);
    }
  }

  const limit = (row: api.PlatformTenantRow, key: string) =>
    plans[row.plan_label]?.[key];
  const usage = (used: number, max: number | undefined) =>
    max === undefined ? String(used) : `${used} / ${max}`;

  return (
    <main className="staff-page">
      <PageHeader
        title="Plans and quotas"
        purpose="Each organization's plan and how much of it is used. The numbers are placeholders until billing is decided; every change is audited."
      />
      {error && <Notice message={error} tone="error" />}
      {notice && <Notice message={notice} />}
      {rows === null ? (
        <Loading label="Loading plans…" />
      ) : (
        <DataTable
          caption="Plans and usage"
          rows={rows}
          rowKey={(row) => row.id}
          empty={<p className="muted">No organizations yet.</p>}
          columns={[
            {
              key: "org",
              header: "Organization",
              cell: (row) => <a href={`/platform/clients/${row.id}`}>{row.name}</a>,
            },
            {
              key: "plan",
              header: "Plan",
              cell: (row) => <StatusBadge value={row.plan_label} />,
            },
            {
              key: "bots",
              header: "Bots",
              className: "num",
              cell: (row) => usage(row.bots, limit(row, "bots")),
            },
            {
              key: "seats",
              header: "Seats",
              className: "num",
              cell: (row) => usage(row.seats, limit(row, "seats")),
            },
            {
              key: "messages",
              header: "Messages this month",
              className: "num",
              cell: (row) =>
                usage(row.messages_this_month, limit(row, "monthly_messages")),
            },
            {
              key: "activity",
              header: "Last activity",
              cell: (row) => row.last_activity ?? "—",
            },
            {
              key: "edit",
              header: "Change",
              cell: (row) =>
                editing === row.id ? (
                  <form
                    aria-label={`Change plan for ${row.name}`}
                    onSubmit={(event) => {
                      event.preventDefault();
                      void save(row);
                    }}
                  >
                    <Field label="Plan">
                      {(control) => (
                        <select
                          {...control}
                          value={plan}
                          onChange={(e) => setPlan(e.target.value)}
                        >
                          {Object.keys(plans).map((value) => (
                            <option key={value}>{value}</option>
                          ))}
                        </select>
                      )}
                    </Field>
                    <Field label="Reason (audited)">
                      {(control) => (
                        <input
                          {...control}
                          required
                          minLength={3}
                          maxLength={500}
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                        />
                      )}
                    </Field>
                    <Button type="submit" disabled={pending}>
                      {pending ? "Saving…" : "Save plan"}
                    </Button>
                    <Button type="button" onClick={() => setEditing(null)}>
                      Cancel
                    </Button>
                  </form>
                ) : (
                  <span>
                    <Button
                      type="button"
                      onClick={() => {
                        setEditing(row.id);
                        setPlan(row.plan_label);
                        setReason("");
                      }}
                    >
                      Change plan
                    </Button>{" "}
                    <a href={`/platform/clients/${row.id}`}>Limits</a>
                  </span>
                ),
            },
          ]}
        />
      )}
    </main>
  );
}
