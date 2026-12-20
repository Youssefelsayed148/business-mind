"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api";
import {
  decideAgentAction,
  isNotAvailable,
  listAgentActions,
  type AgentAction,
} from "@/lib/agent-api";
import { useAgent } from "@/lib/agent-state";
import { ACTION_STATUSES, humanize, toneFor, toolLabel } from "@/lib/agent-ui";
import {
  Button,
  DataTable,
  Dialog,
  Empty,
  Field,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";

type Pending = { action: AgentAction; decision: "approve" | "reject" };

/** /agent/actions: the action ledger. Supervised mode: a person approves confirmed requests. */
export default function AgentActionsPage() {
  const { tenantId, load } = useAgent();
  const supervised =
    load.kind === "ready" && load.settings.autonomy === "supervised";
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<AgentAction[] | null>(null);
  const [state, setState] = useState<
    "loading" | "ready" | "unavailable" | "failed"
  >("loading");
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{
    tone: "info" | "error";
    text: string;
  } | null>(null);

  useEffect(() => {
    let live = true;
    listAgentActions(tenantId, status || undefined)
      .then((answer) => {
        if (!live) return;
        setRows(answer.items);
        setState("ready");
      })
      .catch((error) => {
        if (live) setState(isNotAvailable(error) ? "unavailable" : "failed");
      });
    return () => {
      live = false;
    };
  }, [tenantId, status, attempt]);

  async function decide() {
    if (!pending) return;
    const { action, decision } = pending;
    setPending(null);
    setBusy(true);
    setMessage(null);
    try {
      const result = await decideAgentAction(tenantId, action.id, decision);
      setRows((current) =>
        (current ?? []).map((row) =>
          row.id === action.id
            ? { ...row, status: result.status, result_code: result.result_code }
            : row,
        ),
      );
      setMessage({
        tone: "info",
        text:
          decision === "approve"
            ? `Approved. Result: ${humanize(result.status)}. The customer was told.`
            : "Rejected. The customer was told.",
      });
    } catch (error) {
      if (isNotAvailable(error)) {
        setMessage({
          tone: "error",
          text: "You can view actions but not approve or reject them.",
        });
      } else if (error instanceof ApiError && error.status === 409) {
        setMessage({
          tone: "error",
          text:
            error.code === "ACTION_EXPIRED"
              ? "This request expired before it was approved."
              : "This request is no longer waiting for approval.",
        });
        setAttempt((n) => n + 1);
      } else {
        setMessage({ tone: "error", text: "That did not work. Try again." });
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Actions"
        purpose="Every change the agent proposed or made, newest first."
      />
      {supervised && (
        <p className="muted" data-testid="actions-supervised">
          Supervised mode: requests the customer confirmed wait here until a
          person approves them.
        </p>
      )}
      <div className="agent-filter">
        <Field label="Status">
          {(control) => (
            <select
              {...control}
              data-testid="actions-status"
              value={status}
              onChange={(event) => {
                setState("loading");
                setStatus(event.target.value);
              }}
            >
              <option value="">All</option>
              {ACTION_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      {message && (
        <Notice tone={message.tone} message={message.text} scope="item" />
      )}
      {state === "loading" ? (
        <Loading />
      ) : state === "unavailable" ? (
        <Notice message="You do not have access to the action log." />
      ) : state === "failed" ? (
        <Notice
          tone="error"
          message="The actions could not be loaded."
          onRetry={() => {
            setState("loading");
            setAttempt((n) => n + 1);
          }}
          retryLabel="Try again"
        />
      ) : (
        <DataTable
          caption="Agent actions"
          data-testid="actions-table"
          rows={rows ?? []}
          rowKey={(row) => row.id}
          empty={<Empty>No actions yet.</Empty>}
          columns={[
            {
              key: "summary",
              header: "Request",
              cell: (row) => (
                <span dir="auto" className="wrap-anywhere">
                  {row.summary}
                </span>
              ),
            },
            { key: "tool", header: "Tool", cell: (row) => toolLabel(row.tool) },
            {
              key: "status",
              header: "Status",
              cell: (row) => (
                <StatusBadge value={row.status} tone={toneFor(row.status)} />
              ),
            },
            {
              key: "result",
              header: "Result",
              cell: (row) =>
                row.result_code ? humanize(row.result_code.toLowerCase()) : "-",
            },
            {
              key: "when",
              header: "Updated",
              cell: (row) => new Date(row.updated_at).toLocaleString(),
            },
            {
              key: "open",
              header: "",
              label: "",
              cell: (row) => (
                <span className="agent-row-actions">
                  <Link href={`/app/${tenantId}/inbox/${row.conversation_id}`}>
                    Conversation
                  </Link>
                  {supervised && row.status === "confirmed" && (
                    <>
                      <Button
                        disabled={busy}
                        data-testid={`action-approve-${row.id}`}
                        onClick={() =>
                          setPending({ action: row, decision: "approve" })
                        }
                      >
                        Approve
                      </Button>
                      <Button
                        variant="danger"
                        disabled={busy}
                        data-testid={`action-reject-${row.id}`}
                        onClick={() =>
                          setPending({ action: row, decision: "reject" })
                        }
                      >
                        Reject
                      </Button>
                    </>
                  )}
                </span>
              ),
            },
          ]}
        />
      )}
      <Dialog
        open={pending !== null}
        onClose={() => setPending(null)}
        title={
          pending?.decision === "reject"
            ? "Reject this request?"
            : "Approve this request?"
        }
        data-testid="action-dialog"
      >
        {pending && (
          <>
            <p className="field-hint">The request, as the server wrote it:</p>
            <p
              dir="auto"
              className="agent-summary"
              data-testid="action-dialog-summary"
            >
              {pending.action.summary}
            </p>
            <p>
              {pending.decision === "approve"
                ? "Business Mind will now carry it out in your store and tell the customer the result."
                : "Nothing changes in your store. The customer is told it was not done."}
            </p>
            <div className="action-row">
              <Button
                variant="quiet"
                autoFocus
                onClick={() => setPending(null)}
              >
                Cancel
              </Button>
              <Button
                variant={pending.decision === "reject" ? "danger" : "primary"}
                onClick={() => void decide()}
                data-testid="action-dialog-confirm"
              >
                {pending.decision === "reject" ? "Reject" : "Approve"}
              </Button>
            </div>
          </>
        )}
      </Dialog>
    </>
  );
}
