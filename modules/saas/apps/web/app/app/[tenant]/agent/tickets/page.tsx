"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { isNotAvailable, listTickets, type Ticket } from "@/lib/agent-api";
import { useAgent } from "@/lib/agent-state";
import { TICKET_STATUSES, humanize, toneFor } from "@/lib/agent-ui";
import {
  Button,
  DataTable,
  Empty,
  Field,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";

/** /agent/tickets: tickets opened by the agent or by staff. */
export default function AgentTicketsPage() {
  const { tenantId } = useAgent();
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<Ticket[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [state, setState] = useState<
    "loading" | "ready" | "unavailable" | "failed"
  >("loading");
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);

  useEffect(() => {
    let live = true;
    listTickets(tenantId, { status: status || undefined })
      .then((page) => {
        if (!live) return;
        setRows(page.items);
        setNext(page.next_offset);
        setState("ready");
      })
      .catch((error) => {
        if (live) setState(isNotAvailable(error) ? "unavailable" : "failed");
      });
    return () => {
      live = false;
    };
  }, [tenantId, status, attempt]);

  async function loadMore() {
    if (next === null) return;
    setMore(true);
    try {
      const page = await listTickets(tenantId, {
        status: status || undefined,
        offset: next,
      });
      setRows((current) => [...current, ...page.items]);
      setNext(page.next_offset);
    } catch {
      setState("failed");
    } finally {
      setMore(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Tickets"
        purpose="Problems the agent or your team opened for a person to follow up."
      />
      <div className="agent-filter">
        <Field label="Status">
          {(control) => (
            <select
              {...control}
              data-testid="tickets-status"
              value={status}
              onChange={(event) => {
                setState("loading");
                setStatus(event.target.value);
              }}
            >
              <option value="">All</option>
              {TICKET_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      {state === "loading" ? (
        <Loading />
      ) : state === "unavailable" ? (
        <Notice message="You do not have access to tickets." />
      ) : state === "failed" ? (
        <Notice
          tone="error"
          message="The tickets could not be loaded."
          onRetry={() => {
            setState("loading");
            setAttempt((n) => n + 1);
          }}
          retryLabel="Try again"
        />
      ) : (
        <>
          <DataTable
            caption="Tickets"
            data-testid="tickets-table"
            rows={rows}
            rowKey={(row) => row.id}
            empty={
              <Empty>No tickets{status ? ` with status ${status}` : ""}.</Empty>
            }
            columns={[
              {
                key: "number",
                header: "Ticket",
                cell: (row) => (
                  <Link href={`/app/${tenantId}/agent/tickets/${row.id}`}>
                    #{row.number}
                  </Link>
                ),
              },
              {
                key: "subject",
                header: "Subject",
                cell: (row) => (
                  <span dir="auto" className="wrap-anywhere">
                    {row.subject}
                  </span>
                ),
              },
              {
                key: "category",
                header: "Category",
                cell: (row) => humanize(row.category),
              },
              {
                key: "priority",
                header: "Priority",
                cell: (row) => (
                  <StatusBadge
                    value={row.priority}
                    tone={toneFor(row.priority)}
                  />
                ),
              },
              {
                key: "status",
                header: "Status",
                cell: (row) => (
                  <StatusBadge value={row.status} tone={toneFor(row.status)} />
                ),
              },
              {
                key: "source",
                header: "Opened by",
                cell: (row) => (row.source === "agent" ? "AI agent" : "Staff"),
              },
              {
                key: "updated",
                header: "Updated",
                cell: (row) =>
                  row.updated_at
                    ? new Date(row.updated_at).toLocaleString()
                    : "-",
              },
            ]}
          />
          {next !== null && (
            <div className="action-row">
              <Button
                variant="quiet"
                disabled={more}
                onClick={() => void loadMore()}
              >
                {more ? "Loading..." : "Load more"}
              </Button>
            </div>
          )}
        </>
      )}
    </>
  );
}
