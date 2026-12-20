"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api";
import {
  addTicketNote,
  decideRefundRequest,
  getTicket,
  isNotAvailable,
  patchTicket,
  type RefundRequest,
  type TicketDetail,
} from "@/lib/agent-api";
import { useAgent } from "@/lib/agent-state";
import {
  TICKET_PRIORITIES,
  TICKET_STATUSES,
  humanize,
  noteAuthorLabel,
  toneFor,
} from "@/lib/agent-ui";
import {
  Button,
  Card,
  Dialog,
  Field,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";

type Message = { tone: "info" | "error"; text: string } | null;

/** /agent/tickets/[ticketId]: facts, notes, status and priority, and a linked refund request. */
export default function AgentTicketPage() {
  const params = useParams<{ ticketId: string }>();
  const ticketId = params.ticketId;
  const { tenantId } = useAgent();
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [state, setState] = useState<
    "loading" | "ready" | "missing" | "failed"
  >("loading");
  const [attempt, setAttempt] = useState(0);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [readOnly, setReadOnly] = useState(false);
  const [message, setMessage] = useState<Message>(null);

  useEffect(() => {
    let live = true;
    getTicket(tenantId, ticketId)
      .then((answer) => {
        if (!live) return;
        setTicket(answer);
        setState("ready");
      })
      .catch((error) => {
        if (live) setState(isNotAvailable(error) ? "missing" : "failed");
      });
    return () => {
      live = false;
    };
  }, [tenantId, ticketId, attempt]);

  const back = (
    <p>
      <Link href={`/app/${tenantId}/agent/tickets`}>Back to tickets</Link>
    </p>
  );
  if (state === "loading") return <Loading />;
  if (state === "missing" || (state === "ready" && !ticket)) {
    return (
      <>
        <PageHeader title="Ticket" />
        <Notice message="This ticket was not found, or you do not have access to it." />
        {back}
      </>
    );
  }
  if (state === "failed" || !ticket) {
    return (
      <>
        <PageHeader title="Ticket" />
        <Notice
          tone="error"
          message="The ticket could not be loaded."
          onRetry={() => {
            setState("loading");
            setAttempt((n) => n + 1);
          }}
          retryLabel="Try again"
        />
      </>
    );
  }

  async function write(run: () => Promise<void>, fallback: string) {
    setBusy(true);
    setMessage(null);
    try {
      await run();
    } catch (error) {
      if (isNotAvailable(error)) {
        setReadOnly(true);
      } else {
        setMessage({ tone: "error", text: fallback });
      }
    } finally {
      setBusy(false);
    }
  }

  const change = (body: { status?: string; priority?: string }) =>
    void write(async () => {
      const updated = await patchTicket(tenantId, ticket.id, body);
      setTicket({ ...ticket, ...updated });
      setMessage({ tone: "info", text: "Ticket updated." });
    }, "The ticket could not be changed. Try again.");

  return (
    <>
      <PageHeader
        eyebrow={`Ticket #${ticket.number}`}
        title={<bdi>{ticket.subject}</bdi>}
        actions={
          <StatusBadge value={ticket.status} tone={toneFor(ticket.status)} />
        }
      />
      {back}
      {readOnly && (
        <div data-testid="ticket-read-only">
          <Notice message="You can view this ticket but not change it." />
        </div>
      )}
      {message && (
        <Notice tone={message.tone} message={message.text} scope="item" />
      )}

      <div className="agent-ticket">
        <Card title="Details">
          <dl className="agent-facts">
            <div>
              <dt>Category</dt>
              <dd>{humanize(ticket.category)}</dd>
            </div>
            <div>
              <dt>Opened by</dt>
              <dd>{ticket.source === "agent" ? "AI agent" : "Staff"}</dd>
            </div>
            {ticket.order_ref_external && (
              <div>
                <dt>Order</dt>
                <dd dir="auto" className="wrap-anywhere">
                  {ticket.order_ref_external}
                </dd>
              </div>
            )}
            <div>
              <dt>Created</dt>
              <dd>
                {ticket.created_at
                  ? new Date(ticket.created_at).toLocaleString()
                  : "-"}
              </dd>
            </div>
            {ticket.conversation_id && (
              <div>
                <dt>Conversation</dt>
                <dd>
                  <Link
                    href={`/app/${tenantId}/inbox/${ticket.conversation_id}`}
                  >
                    Open conversation
                  </Link>
                </dd>
              </div>
            )}
          </dl>
          {ticket.summary && (
            <>
              <h3 className="agent-subhead">Summary</h3>
              <p
                dir="auto"
                className="agent-summary"
                data-testid="ticket-summary"
              >
                {ticket.summary}
              </p>
            </>
          )}
          <div className="agent-ticket-controls">
            <Field label="Status">
              {(control) => (
                <select
                  {...control}
                  data-testid="ticket-status"
                  value={ticket.status}
                  disabled={busy || readOnly}
                  onChange={(event) => change({ status: event.target.value })}
                >
                  {TICKET_STATUSES.map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Priority">
              {(control) => (
                <select
                  {...control}
                  data-testid="ticket-priority"
                  value={ticket.priority}
                  disabled={busy || readOnly}
                  onChange={(event) => change({ priority: event.target.value })}
                >
                  {TICKET_PRIORITIES.map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
        </Card>

        {ticket.refund_request && (
          <RefundCard
            tenantId={tenantId}
            request={ticket.refund_request}
            onDecided={(request) =>
              setTicket({ ...ticket, refund_request: request })
            }
          />
        )}

        <Card title="Notes">
          {ticket.notes.length === 0 ? (
            <p className="muted">No notes yet.</p>
          ) : (
            <ol className="agent-notes" data-testid="ticket-notes">
              {ticket.notes.map((item) => (
                <li key={item.id} className="agent-note">
                  <div className="agent-note-head">
                    <StatusBadge
                      value={item.author_type}
                      tone={toneFor(item.author_type)}
                      data-testid="note-author"
                    >
                      {noteAuthorLabel(item.author_type)}
                    </StatusBadge>
                    <small className="muted">
                      {item.created_at
                        ? new Date(item.created_at).toLocaleString()
                        : ""}
                    </small>
                  </div>
                  <p dir="auto" className="agent-summary">
                    {item.text}
                  </p>
                </li>
              ))}
            </ol>
          )}
          {!readOnly && (
            <form
              className="agent-note-form"
              onSubmit={(event) => {
                event.preventDefault();
                const text = note.trim();
                if (!text) return;
                void write(async () => {
                  const created = await addTicketNote(
                    tenantId,
                    ticket.id,
                    text,
                  );
                  setTicket({ ...ticket, notes: [...ticket.notes, created] });
                  setNote("");
                }, "The note could not be added. Try again.");
              }}
            >
              <Field
                label="Add a staff note"
                hint="Visible to your team only, never to the customer."
              >
                {(control) => (
                  <textarea
                    {...control}
                    data-testid="ticket-note"
                    dir="auto"
                    rows={3}
                    maxLength={2000}
                    disabled={busy}
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                  />
                )}
              </Field>
              <div className="action-row">
                <Button
                  type="submit"
                  disabled={busy || !note.trim()}
                  data-testid="ticket-note-add"
                >
                  Add note
                </Button>
              </div>
            </form>
          )}
        </Card>
      </div>
    </>
  );
}

function RefundCard({
  tenantId,
  request,
  onDecided,
}: {
  tenantId: string;
  request: RefundRequest;
  onDecided: (request: RefundRequest) => void;
}) {
  const [pending, setPending] = useState<"approve" | "reject" | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);
  const open = request.status === "requested";

  async function decide() {
    if (!pending) return;
    const decision = pending;
    setPending(null);
    setBusy(true);
    setMessage(null);
    try {
      const updated = await decideRefundRequest(
        tenantId,
        request.id,
        decision,
        note,
      );
      onDecided(updated);
      setNote("");
      setMessage({
        tone: "info",
        text:
          decision === "approve"
            ? "Decision recorded: approved. Remember to issue the refund in your store or payment system."
            : "Decision recorded: rejected.",
      });
    } catch (error) {
      if (isNotAvailable(error)) {
        setMessage({
          tone: "error",
          text: "Only owners and admins can decide refund requests.",
        });
      } else if (error instanceof ApiError && error.status === 409) {
        setMessage({
          tone: "error",
          text: "This refund request was already decided.",
        });
      } else {
        setMessage({
          tone: "error",
          text: "The decision could not be saved. Try again.",
        });
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title="Refund request"
      data-testid="refund-card"
      actions={
        <StatusBadge value={request.status} tone={toneFor(request.status)} />
      }
    >
      <p className="agent-money-note" role="note" data-testid="refund-no-money">
        Approving records your decision only. Business Mind does not move any
        money: issue the refund yourself in your store or payment system.
      </p>
      <dl className="agent-facts">
        <div>
          <dt>Order</dt>
          <dd dir="auto">#{request.order_number}</dd>
        </div>
        <div>
          <dt>Order total</dt>
          <dd dir="ltr">
            {request.order_total} {request.currency}
          </dd>
        </div>
        <div>
          <dt>Reason</dt>
          <dd>{humanize(request.reason)}</dd>
        </div>
        {request.decided_at && (
          <div>
            <dt>Decided</dt>
            <dd>{new Date(request.decided_at).toLocaleString()}</dd>
          </div>
        )}
      </dl>
      {request.requested_lines.length > 0 && (
        <>
          <h3 className="agent-subhead">Items</h3>
          <ul className="agent-lines">
            {request.requested_lines.map((line, index) => (
              <li key={index} dir="auto">
                {line.quantity ?? 1} x {line.title ?? "-"}
                {line.unit_price
                  ? ` (${line.unit_price} ${request.currency})`
                  : ""}
              </li>
            ))}
          </ul>
        </>
      )}
      {request.customer_note && (
        <>
          <h3 className="agent-subhead">Customer note</h3>
          <p dir="auto" className="agent-summary">
            {request.customer_note}
          </p>
        </>
      )}
      {request.decision_note && (
        <>
          <h3 className="agent-subhead">Decision note</h3>
          <p dir="auto" className="agent-summary">
            {request.decision_note}
          </p>
        </>
      )}
      {message && (
        <Notice tone={message.tone} message={message.text} scope="item" />
      )}
      {open && (
        <>
          <Field
            label="Decision note (optional)"
            hint="For your team. The customer does not see it."
          >
            {(control) => (
              <textarea
                {...control}
                data-testid="refund-note"
                dir="auto"
                rows={2}
                maxLength={1000}
                disabled={busy}
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
            )}
          </Field>
          <div className="action-row">
            <Button
              disabled={busy}
              onClick={() => setPending("approve")}
              data-testid="refund-approve"
            >
              Approve
            </Button>
            <Button
              variant="danger"
              disabled={busy}
              onClick={() => setPending("reject")}
              data-testid="refund-reject"
            >
              Reject
            </Button>
          </div>
        </>
      )}
      <Dialog
        open={pending !== null}
        onClose={() => setPending(null)}
        title={
          pending === "reject"
            ? "Reject this refund request?"
            : "Approve this refund request?"
        }
        data-testid="refund-dialog"
      >
        <p>
          {pending === "reject"
            ? "The request is marked rejected."
            : "The request is marked approved. No money is moved by Business Mind; you issue the refund in your store or payment system."}
        </p>
        <div className="action-row">
          <Button variant="quiet" autoFocus onClick={() => setPending(null)}>
            Cancel
          </Button>
          <Button
            variant={pending === "reject" ? "danger" : "primary"}
            onClick={() => void decide()}
            data-testid="refund-dialog-confirm"
          >
            {pending === "reject" ? "Reject" : "Approve"}
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}
