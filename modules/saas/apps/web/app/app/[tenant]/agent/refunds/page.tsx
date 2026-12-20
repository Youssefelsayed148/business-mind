"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  isNotAvailable,
  listRefundRequests,
  type RefundRequest,
} from "@/lib/agent-api";
import { useAgent } from "@/lib/agent-state";
import { REFUND_STATUSES, humanize, toneFor } from "@/lib/agent-ui";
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

/** /agent/refunds: refund requests the agent collected. A person decides on the ticket. */
export default function AgentRefundsPage() {
  const { tenantId } = useAgent();
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<RefundRequest[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [state, setState] = useState<
    "loading" | "ready" | "unavailable" | "failed"
  >("loading");
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);

  useEffect(() => {
    let live = true;
    listRefundRequests(tenantId, { status: status || undefined })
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
      const page = await listRefundRequests(tenantId, {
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
        title="Refund requests"
        purpose="Requests the agent collected. Open the ticket to approve or reject; no money is moved by Business Mind."
      />
      <div className="agent-filter">
        <Field label="Status">
          {(control) => (
            <select
              {...control}
              data-testid="refunds-status"
              value={status}
              onChange={(event) => {
                setState("loading");
                setStatus(event.target.value);
              }}
            >
              <option value="">All</option>
              {REFUND_STATUSES.map((value) => (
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
        <Notice message="You do not have access to refund requests." />
      ) : state === "failed" ? (
        <Notice
          tone="error"
          message="The refund requests could not be loaded."
          onRetry={() => {
            setState("loading");
            setAttempt((n) => n + 1);
          }}
          retryLabel="Try again"
        />
      ) : (
        <>
          <DataTable
            caption="Refund requests"
            data-testid="refunds-table"
            rows={rows}
            rowKey={(row) => row.id}
            empty={
              <Empty>
                No refund requests{status ? ` with status ${status}` : ""}.
              </Empty>
            }
            columns={[
              {
                key: "order",
                header: "Order",
                cell: (row) => <bdi>#{row.order_number}</bdi>,
              },
              {
                key: "total",
                header: "Order total",
                cell: (row) => (
                  <span dir="ltr">
                    {row.order_total} {row.currency}
                  </span>
                ),
              },
              {
                key: "reason",
                header: "Reason",
                cell: (row) => humanize(row.reason),
              },
              {
                key: "status",
                header: "Status",
                cell: (row) => (
                  <StatusBadge value={row.status} tone={toneFor(row.status)} />
                ),
              },
              {
                key: "created",
                header: "Requested",
                cell: (row) =>
                  row.created_at
                    ? new Date(row.created_at).toLocaleString()
                    : "-",
              },
              {
                key: "ticket",
                header: "Ticket",
                cell: (row) => (
                  <Link
                    href={`/app/${tenantId}/agent/tickets/${row.ticket_id}`}
                  >
                    {row.ticket_number !== null
                      ? `Ticket #${row.ticket_number}`
                      : "Open ticket"}
                  </Link>
                ),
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
