"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import {
  DataTable,
  LinkButton,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";
import "@/app/staff-screens.css";

/** Signups (W7): newest organizations, read-only. Blocked attempts are not recorded yet. */
export default function SignupsPage() {
  const [rows, setRows] = useState<api.PlatformTenantRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const timer = setTimeout(() => {
      api
        .platformTenants("limit=50")
        .then((result) => setRows(result.tenants))
        .catch(() => setError("Could not load signups."));
    }, 0);
    return () => clearTimeout(timer);
  }, []);
  return (
    <main className="staff-page">
      <PageHeader
        title="Signups"
        purpose="The newest organizations first, with what they have set up. Use it to spot odd signups; open one to pause or suspend it."
        actions={
          <LinkButton href="/platform/audit">Open the audit trail</LinkButton>
        }
      />
      <Notice
        tone="info"
        message="Blocked attempts (disposable email, rate limit) are not recorded yet, so they cannot be listed here. Adding that needs its own small change."
      />
      {error && <Notice message={error} tone="error" />}
      {rows === null ? (
        <Loading label="Loading signups…" />
      ) : (
        <DataTable
          caption="Newest organizations"
          rows={rows}
          rowKey={(row) => row.id}
          empty={<p className="muted">No organizations yet.</p>}
          columns={[
            {
              key: "org",
              header: "Organization",
              cell: (row) => <a href={`/platform/clients/${row.id}`}>{row.name}</a>,
            },
            { key: "plan", header: "Plan", cell: (row) => row.plan_label },
            {
              key: "status",
              header: "Status",
              cell: (row) => <StatusBadge value={row.status} />,
            },
            { key: "bots", header: "Bots", className: "num", cell: (row) => row.bots },
            { key: "seats", header: "Seats", className: "num", cell: (row) => row.seats },
            {
              key: "messages",
              header: "Messages (month)",
              className: "num",
              cell: (row) => row.messages_this_month,
            },
            {
              key: "activity",
              header: "Last activity",
              cell: (row) => row.last_activity ?? "No activity yet",
            },
          ]}
        />
      )}
    </main>
  );
}
