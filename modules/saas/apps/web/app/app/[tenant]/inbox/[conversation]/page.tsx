"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { AgentStepsPanel } from "@/lib/agent-steps-panel";
import {
  AutomationName,
  automationKind,
  isCustomerAction,
} from "@/lib/automation-label";
import { MessageBody } from "@/lib/message-body";
import {
  ChannelDelivery,
  ChannelReplyFields,
  connectionReplyBlock,
} from "@/lib/channel-delivery";
import { ChannelIcon, ChannelPill } from "@/lib/channel-icon";
import { Icon } from "@/lib/icons";
import { InboxList } from "@/lib/inbox-list";
import { humanLabel } from "@/lib/labels";
import * as api from "@/lib/api";
import type { InboxThread, Member } from "@/lib/api";
import { roleSatisfies, useSession } from "@/lib/session";
import { Button, LinkButton, Loading, Notice, StatusBadge } from "@/lib/ui";
import "@/app/inbox-screen.css";
import "@/app/channels-screen.css";

export default function InboxConversationPage() {
  const params = useParams<{ tenant: string; conversation: string }>();
  const search = useSearchParams();
  const tenantId = params.tenant;
  const conversationId = params.conversation;
  const { me, roleIn } = useSession();
  const canEdit =
    !me?.is_platform_staff &&
    roleSatisfies(roleIn(tenantId), "editor") &&
    !!me?.memberships?.some((member) => member.tenant_id === tenantId);

  const [thread, setThread] = useState<InboxThread | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [reply, setReply] = useState("");
  const [note, setNote] = useState("");
  const [tag, setTag] = useState("");
  // The thread endpoint does not return tags; the tag calls return the full list.
  const [tagList, setTagList] = useState<string[] | null>(null);
  const [assignee, setAssignee] = useState("");
  const [composerTab, setComposerTab] = useState<"reply" | "note">("reply");
  // Below 1025 px the details pane is a bottom sheet and starts closed. Nothing that depends on
  // this renders before the thread has loaded, so reading the window here is safe.
  const [showDetails, setShowDetails] = useState(
    () =>
      typeof window === "undefined" ||
      !window.matchMedia("(max-width: 1024px)").matches,
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const closeDetailsRef = useRef<HTMLButtonElement>(null);

  // Sheet mode: focus the close button and close on Escape.
  useEffect(() => {
    if (!showDetails || !window.matchMedia("(max-width: 1024px)").matches)
      return;
    closeDetailsRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setShowDetails(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [showDetails]);

  const load = useCallback(async () => {
    try {
      const data = await api.getInboxThread(tenantId, conversationId);
      setThread(data);
      setAssignee(data.conversation.assigned_user_id ?? "");
      setError(null);
      if (canEdit) await api.markInboxRead(tenantId, conversationId);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not load conversation.",
      );
    }
  }, [conversationId, tenantId, canEdit]);

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    const stream = new EventSource(`/api/v1/tenants/${tenantId}/inbox/events`);
    const refresh = () => void load();
    stream.addEventListener("inbox.update", refresh);
    return () => {
      clearTimeout(timer);
      stream.close();
    };
  }, [load, tenantId]);

  useEffect(() => {
    if (!canEdit) return;
    const timer = setTimeout(() => {
      void api
        .listAssignees(tenantId)
        .then((res) =>
          setMembers(
            Array.isArray(res)
              ? res
              : Array.isArray((res as { members?: Member[] })?.members)
                ? (res as { members: Member[] }).members
                : [],
          ),
        )
        .catch(() => setMembers([]));
    }, 0);
    return () => clearTimeout(timer);
  }, [tenantId, canEdit]);

  const threadRef = useRef<HTMLElement>(null);
  const messageCount = thread?.messages?.length ?? 0;
  useEffect(() => {
    const el = threadRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messageCount]);

  async function run(action: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The action failed.");
    } finally {
      setBusy(false);
    }
  }

  const backHref = `/app/${tenantId}/inbox${search.toString() ? `?${search.toString()}` : ""}`;

  if (!thread) {
    return (
      <div className="inbox-workspace is-three-pane">
        <div className="inbox-side">
          <InboxList compact selectedId={conversationId} />
        </div>
        <section className="conversation-pane" aria-label="Conversation">
          <div className="conversation-head">
            <LinkButton
              variant="ghost"
              size="sm"
              icon="arrow-left"
              href={backHref}
              className="head-back"
            >
              Back to inbox
            </LinkButton>
          </div>
          {error ? (
            <Notice message={error} tone="error" />
          ) : (
            <Loading label="Loading conversation…" />
          )}
        </section>
      </div>
    );
  }

  const conversation =
    thread.conversation ?? (thread as unknown as api.InboxConversation);
  if (!conversation) {
    return (
      <div className="inbox-workspace is-three-pane">
        <div className="inbox-side">
          <InboxList compact selectedId={conversationId} />
        </div>
        <section className="conversation-pane" aria-label="Conversation">
          <Loading label="Loading conversation…" />
        </section>
      </div>
    );
  }

  const sendReply = () =>
    run(async () => {
      await api.sendAgentReply(tenantId, conversationId, reply);
      setReply("");
    });

  const saveNote = () =>
    run(async () => {
      await api.addConversationNote(tenantId, conversationId, note);
      setNote("");
    });

  const assign = (value: string) =>
    run(() =>
      api.inboxAction(tenantId, conversationId, "assign", {
        assigned_user_id: value || null,
      }),
    );

  const contactName = conversation?.contact_name?.trim() || "Visitor";
  const contactInitial = (contactName.charAt(0) || "V").toUpperCase();

  return (
    <div
      className={`inbox-workspace is-three-pane ${showDetails ? "with-details" : "details-collapsed"}`}
    >
      {/* Pane 1: Queue (Left) */}
      <div className="inbox-side">
        <InboxList compact selectedId={conversationId} />
      </div>

      {/* Pane 2: Feed & Composer (Center) */}
      <section className="conversation-pane" aria-label="Conversation">
        {/* Streamlined, modern conversation header */}
        <div className="conversation-head">
          <div className="conversation-head-left">
            <LinkButton
              variant="ghost"
              size="sm"
              icon="arrow-left"
              href={backHref}
              className="head-back"
            >
              Back to inbox
            </LinkButton>
            <div className="conversation-title-block">
              <h2 dir="auto" className="conversation-title-text">
                {conversation.contact_name?.trim() || "Conversation"}
              </h2>
              <div className="conversation-meta-chips" data-scroll-ok>
                <span className="channel-badge" data-testid="inbox-channel">
                  <ChannelIcon channel={conversation.channel} size={13} />
                  <span>{humanLabel(conversation.channel)}</span>
                </span>
                {conversation.connection_name && (
                  <span
                    dir="auto"
                    data-testid="inbox-connection"
                    className="connection-badge"
                  >
                    {conversation.connection_name}
                  </span>
                )}
                {conversation.campaign_name && (
                  <span className="channel-badge" data-testid="inbox-campaign">
                    From campaign: <bdi>{conversation.campaign_name}</bdi>
                  </span>
                )}
                <strong
                  data-testid="inbox-status"
                  title={conversation.status}
                  data-value={conversation.status}
                >
                  <StatusBadge value={conversation.status}>
                    {humanLabel(conversation.status)}
                  </StatusBadge>
                </strong>
                <span data-testid="inbox-mode" className="mode-badge">
                  {conversation.mode === "human" ? "Human" : "AI"} mode
                </span>
              </div>
            </div>
          </div>
          <div className="conversation-head-actions">
            {canEdit && conversation.status !== "resolved" && (
              <>
                {conversation.mode === "human" ? (
                  <Button
                    variant="quiet"
                    disabled={busy}
                    onClick={() =>
                      void run(() =>
                        api.inboxAction(
                          tenantId,
                          conversationId,
                          "return-to-ai",
                        ),
                      )
                    }
                  >
                    Return to AI
                  </Button>
                ) : (
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void run(() =>
                        api.inboxAction(tenantId, conversationId, "takeover"),
                      )
                    }
                  >
                    Take over
                  </Button>
                )}
                <Button
                  variant="quiet"
                  className="head-resolve"
                  disabled={busy}
                  onClick={() =>
                    void run(() =>
                      api.inboxAction(tenantId, conversationId, "resolve"),
                    )
                  }
                >
                  <Icon name="check" size={14} />
                  Resolve
                </Button>
              </>
            )}
            <button
              type="button"
              className={`context-toggle-button ${showDetails ? "is-open" : ""}`}
              aria-label={
                showDetails
                  ? "Hide conversation details"
                  : "Show conversation details"
              }
              title={
                showDetails
                  ? "Hide conversation details"
                  : "Show conversation details"
              }
              onClick={() => setShowDetails(!showDetails)}
            >
              <Icon
                name={showDetails ? "panel-right-close" : "panel-right-open"}
                size={16}
              />
              <span className="context-toggle-label">Details</span>
            </button>
          </div>
        </div>

        {me?.is_platform_staff && (
          <p role="note" className="staff-note">
            Staff view is read-only; replies come from client team members
          </p>
        )}
        {error && <Notice message={error} tone="error" />}

        {/* Scrollable Chat Feed */}
        <section
          ref={threadRef}
          aria-label="Thread"
          data-testid="inbox-thread"
          className="inbox-thread-scroll"
        >
          <ol className="chat-thread">
            {thread.messages.map((message) => {
              const isNote =
                message.sender_type === "system" &&
                message.text.startsWith("Internal note: ");
              const noteText = isNote
                ? message.text.slice("Internal note: ".length)
                : message.text;
              return (
                <li
                  key={message.id}
                  data-role={isNote ? "note" : message.sender_type}
                  data-from={
                    isCustomerAction(message.automation) ? "customer" : undefined
                  }
                  className={`chat-bubble-item ${isNote ? "is-internal-note" : ""}`}
                >
                  <div className="bubble-header">
                    <strong className="bubble-sender">
                      {isNote ? (
                        <>
                          <Icon
                            name="lock"
                            size={12}
                            className="note-lock-icon"
                          />
                          <span>Internal note</span>
                        </>
                      ) : message.sender_type === "visitor" ? (
                        "Visitor"
                      ) : message.sender_type === "ai" ? (
                        "Assistant"
                      ) : message.sender_type === "agent" ? (
                        "Agent"
                      ) : message.automation ? (
                        <span data-testid="message-automation">
                          <AutomationName label={message.automation} />
                          {" · "}
                          {automationKind(message.automation)}
                        </span>
                      ) : (
                        "Conversation event"
                      )}
                    </strong>
                    <time
                      className="muted message-time"
                      dateTime={message.created_at}
                      title={new Date(message.created_at).toLocaleString()}
                    >
                      {new Date(message.created_at).toLocaleTimeString([], {
                        hour: "numeric",
                        minute: "2-digit",
                      })}
                    </time>
                  </div>
                  <div dir="auto" className="message-text">
                    {message.sender_type === "ai" && !isNote ? (
                      <MessageBody text={noteText} />
                    ) : (
                      noteText
                    )}
                  </div>
                  {me?.is_platform_staff &&
                    (message.citations?.length ?? 0) > 0 && (
                      <details className="source-details" open>
                        <summary>
                          Sources ({message.citations?.length ?? 0})
                        </summary>
                        <ul aria-label="Sources" data-testid="thread-citations">
                          {message.citations.map((citation) => (
                            <li key={citation.chunk_id}>
                              {citation.title ?? citation.heading ?? "Source"}
                              {citation.page_ref
                                ? ` · ${citation.page_ref}`
                                : ""}
                              {citation.source_url &&
                              ["https:", "http:"].some((protocol) =>
                                citation.source_url?.startsWith(protocol),
                              ) ? (
                                <>
                                  {" "}
                                  ·{" "}
                                  <a
                                    href={citation.source_url}
                                    target="_blank"
                                    rel="noreferrer noopener"
                                  >
                                    Open source
                                  </a>
                                </>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  <ChannelDelivery
                    channel={conversation.channel}
                    message={message}
                    resendBusy={busy}
                    onResend={
                      canEdit && conversation.connection_status === "active"
                        ? () =>
                            void run(() =>
                              api.resendChannelMessage(
                                tenantId,
                                conversationId,
                                message.id,
                              ),
                            )
                        : undefined
                    }
                  />
                  {message.can_answer === true &&
                    message.sender_type === "ai" && (
                      <small className="ai-reply-label">Assistant reply</small>
                    )}
                  {(message.feedback?.length ?? 0) > 0 && (
                    <p
                      aria-label="Visitor feedback"
                      className="visitor-feedback-text"
                    >
                      Visitor feedback:{" "}
                      {message.feedback
                        ?.map((rating) =>
                          rating === "up" ? "Helpful" : "Not helpful",
                        )
                        .join(", ")}
                    </p>
                  )}
                  {message.needs_human && (
                    <p role="note" className="human-handoff-alert">
                      Human follow-up requested
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
        </section>

        {/* Unified Tabbed Composer */}
        {canEdit && conversation.status !== "resolved" && (
          <section aria-label="Reply and notes" className="unified-composer">
            <div
              className="composer-tabs"
              role="tablist"
              aria-label="Composer mode"
            >
              <button
                type="button"
                role="tab"
                id="composer-tab-reply"
                aria-selected={composerTab === "reply"}
                aria-controls="composer-panel-reply"
                className={`composer-tab ${composerTab === "reply" ? "is-active" : ""}`}
                onClick={() => setComposerTab("reply")}
              >
                <Icon name="message-square" size={14} />
                <span>Reply</span>
              </button>
              <button
                type="button"
                role="tab"
                id="composer-tab-note"
                aria-selected={composerTab === "note"}
                aria-controls="composer-panel-note"
                className={`composer-tab is-note-tab ${composerTab === "note" ? "is-active" : ""}`}
                onClick={() => setComposerTab("note")}
              >
                <Icon name="lock" size={13} />
                <span>Internal note</span>
                <span className="team-only-pill">Team only</span>
              </button>
            </div>

            {/* Tab 1: Reply */}
            {composerTab === "reply" && (
              <div
                id="composer-panel-reply"
                role="tabpanel"
                aria-labelledby="composer-tab-reply"
                className="composer-panel"
              >
                {conversation.mode === "human" ? (
                  <form
                    className="composer-form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (reply.trim()) void sendReply();
                    }}
                  >
                    <ChannelReplyFields
                      value={reply}
                      busy={busy}
                      block={connectionReplyBlock(
                        conversation.channel,
                        conversation.connection_status,
                      )}
                      onChange={(e) => setReply(e.target.value)}
                    />
                  </form>
                ) : (
                  <div className="composer-ai-notice">
                    <div className="ai-notice-copy">
                      <strong>AI assistant is answering</strong>
                      <p>
                        The AI handles incoming messages in this conversation.
                        Take over to send manual agent replies directly to the
                        visitor.
                      </p>
                    </div>
                    <Button
                      disabled={busy}
                      onClick={() =>
                        void run(() =>
                          api.inboxAction(tenantId, conversationId, "takeover"),
                        )
                      }
                    >
                      Take over
                    </Button>
                  </div>
                )}
              </div>
            )}

            {/* Tab 2: Internal Note */}
            {composerTab === "note" && (
              <div
                id="composer-panel-note"
                role="tabpanel"
                aria-labelledby="composer-tab-note"
                className="composer-panel is-note-panel"
              >
                <form
                  className="composer-form is-note"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (note.trim()) void saveNote();
                  }}
                >
                  <div className="note-privacy-banner">
                    <Icon name="lock" size={13} />
                    <span>
                      Private note: only visible to your teammates, never sent
                      to the visitor.
                    </span>
                  </div>
                  <label className="sr-only" htmlFor="internal-note-textarea">
                    Internal note
                  </label>
                  <textarea
                    id="internal-note-textarea"
                    dir="auto"
                    aria-label="Internal note"
                    placeholder="Write a private note for your team…"
                    value={note}
                    maxLength={4000}
                    onChange={(e) => setNote(e.target.value)}
                    onKeyDown={(e) => {
                      if (
                        (e.metaKey || e.ctrlKey) &&
                        e.key === "Enter" &&
                        note.trim() &&
                        !busy
                      ) {
                        e.preventDefault();
                        void saveNote();
                      }
                    }}
                    rows={3}
                  />
                  <div className="composer-footer">
                    <span className="shortcut-hint">
                      Press ⌘/Ctrl + Enter to add note
                    </span>
                    <Button type="submit" disabled={!note.trim() || busy}>
                      Add note
                    </Button>
                  </div>
                </form>
              </div>
            )}
          </section>
        )}

        {!canEdit && !me?.is_platform_staff && (
          <p className="muted viewer-notice">
            Viewer access: replies and conversation changes are disabled.
          </p>
        )}
      </section>

      {/* Pane 3: Customer Context & Metadata Drawer/Pane (Right) */}
      {showDetails && (
        <button
          type="button"
          className="context-sheet-backdrop"
          aria-label="Close conversation details"
          tabIndex={-1}
          onClick={() => setShowDetails(false)}
        />
      )}
      {showDetails && (
        <aside
          className="conversation-context-pane"
          aria-label="Conversation details"
        >
          <div className="context-sheet-head">
            <h2>Details</h2>
            <button
              ref={closeDetailsRef}
              type="button"
              className="icon-button"
              aria-label="Close conversation details"
              onClick={() => setShowDetails(false)}
            >
              <Icon name="close" size={16} />
            </button>
          </div>
          {canEdit && conversation.status !== "resolved" && (
            <div className="context-card context-sheet-resolve">
              <h3 className="context-card-title">Status</h3>
              <Button
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await api.inboxAction(tenantId, conversationId, "resolve");
                    setShowDetails(false);
                  })
                }
              >
                <Icon name="check" size={14} />
                Resolve conversation
              </Button>
            </div>
          )}
          {/* Quick Actions Card */}
          {canEdit && (
            <div className="context-card">
              <h3 className="context-card-title">Assignee</h3>
              {canEdit && (
                <label className="context-field">
                  <span className="sr-only">Assignee</span>
                  <select
                    aria-label="Assignee"
                    value={assignee}
                    disabled={busy}
                    onChange={(e) => void assign(e.target.value)}
                    className="context-select"
                  >
                    <option value="">Unassigned</option>
                    {(Array.isArray(members) ? members : [])
                      .filter((member) => member.status === "active")
                      .map((member) => (
                        <option key={member.user_id} value={member.user_id}>
                          {member.email} ({member.role})
                        </option>
                      ))}
                  </select>
                </label>
              )}
            </div>
          )}

          {/* Contact & Channel Context Card */}
          <div className="context-card">
            <h3 className="context-card-title">Contact & Channel</h3>
            <div className="contact-overview">
              <span className="contact-avatar" aria-hidden="true">
                {contactInitial}
              </span>
              <div className="contact-meta">
                <strong className="contact-name" dir="auto">
                  {contactName}
                </strong>
                <ChannelPill channel={conversation.channel} />
              </div>
            </div>

            <dl className="context-dl">
              {conversation.connection_name && (
                <div>
                  <dt>Connection</dt>
                  <dd dir="auto">{conversation.connection_name}</dd>
                </div>
              )}
              {conversation.campaign_name && (
                <div>
                  <dt>Campaign</dt>
                  <dd dir="auto">{conversation.campaign_name}</dd>
                </div>
              )}
              {conversation.handoff_reason && (
                <div>
                  <dt>Handoff reason</dt>
                  <dd className="handoff-reason-val">
                    {conversation.handoff_reason}
                  </dd>
                </div>
              )}
              <div>
                <dt>Conversation ID</dt>
                <dd className="mono-id" title={conversation.id}>
                  {conversation.id.slice(0, 12)}…
                </dd>
              </div>
            </dl>

            {conversation.contact_id && (
              <div className="context-profile-footer">
                <Link
                  href={`/app/${tenantId}/contacts/${conversation.contact_id}`}
                  className="contact-profile-link"
                >
                  <span>View contact details</span>
                  <Icon name="arrow-right" size={13} />
                </Link>
              </div>
            )}
          </div>

          {/* Tags Card */}
          <div className="context-card">
            <h3 className="context-card-title">Tags</h3>
            <div className="tag-list">
              {(tagList ?? conversation.tags ?? []).length === 0 && (
                <span className="no-tags-hint">No tags assigned</span>
              )}
              {(tagList ?? conversation.tags ?? []).map((value) => (
                <span key={value} className="tag-item">
                  <bdi>{value}</bdi>
                  {canEdit && (
                    <Button
                      variant="quiet"
                      aria-label={`Remove ${value} tag`}
                      onClick={() =>
                        void run(() =>
                          api
                            .removeInboxTag(tenantId, conversationId, value)
                            .then((result) => setTagList(result.tags)),
                        )
                      }
                    >
                      ×
                    </Button>
                  )}
                </span>
              ))}
            </div>
            {canEdit && (
              <form
                className="context-tag-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (tag.trim())
                    void run(async () => {
                      const result = await api.addInboxTag(
                        tenantId,
                        conversationId,
                        tag,
                      );
                      setTagList(result.tags);
                      setTag("");
                    });
                }}
              >
                <label className="sr-only" htmlFor="context-add-tag-input">
                  Add tag
                </label>
                <input
                  id="context-add-tag-input"
                  placeholder="Add a tag…"
                  value={tag}
                  maxLength={32}
                  onChange={(e) => setTag(e.target.value)}
                  className="context-tag-input"
                />
                <Button type="submit" disabled={!tag.trim() || busy}>
                  Add
                </Button>
              </form>
            )}
          </div>
          <AgentStepsPanel
            tenantId={tenantId}
            conversationId={conversationId}
          />
        </aside>
      )}
    </div>
  );
}
