"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import * as api from "@/lib/api";
import type { ContactProfile } from "@/lib/api";
import { ContactChannelLinks } from "@/lib/contact-channel-links";
import { roleSatisfies, useSession } from "@/lib/session";
import { Icon } from "@/lib/icons";
import { ChannelIcon } from "@/lib/channel-icon";
import {
  Button,
  Card,
  Field,
  FormSection,
  Loading,
  Notice,
  PageHeader,
} from "@/lib/ui";

import "@/app/contacts-screen.css";

type FieldRow = { id: string; key: string; value: string };

export default function ContactPage() {
  const { tenant: tenantId, contactId } = useParams<{
    tenant: string;
    contactId: string;
  }>();
  const router = useRouter();
  const { roleIn } = useSession();
  const role = roleIn(tenantId);
  const canEdit = roleSatisfies(role, "editor");
  const canErase = roleSatisfies(role, "admin");
  const eraseDialog = useRef<HTMLDialogElement>(null);
  const [eraseMessages, setEraseMessages] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [profile, setProfile] = useState<ContactProfile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState("");
  const [fieldRows, setFieldRows] = useState<FieldRow[]>([]);
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [timelineFilter, setTimelineFilter] = useState<"all" | "conversations" | "notes">("all");
  const [mergeTarget, setMergeTarget] = useState("");
  const [contacts, setContacts] = useState<api.Contact[]>([]);
  const [followUps, setFollowUps] = useState<api.FollowUp[]>([]);
  const [selectedConversation, setSelectedConversation] = useState("");
  const [sendAt, setSendAt] = useState("");
  const [followUpText, setFollowUpText] = useState("");

  const load = useCallback(async () => {
    try {
      const [item, scheduled] = await Promise.all([
        api.getContact(tenantId, contactId),
        api.listFollowUps(tenantId),
      ]);
      setProfile(item);
      const custom = item.contact.custom_fields || {};
      setFields(JSON.stringify(custom, null, 2));
      const rows: FieldRow[] = Object.entries(custom).map(([k, v], idx) => ({
        id: `row-${idx}-${Date.now()}`,
        key: k,
        value: typeof v === "object" ? JSON.stringify(v) : String(v ?? ""),
      }));
      setFieldRows(rows);
      setJsonError(null);
      setFollowUps(
        scheduled.follow_ups.filter(
          (followUp) => followUp.contact_id === contactId,
        ),
      );
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not load contact.",
      );
    }
  }, [tenantId, contactId]);
  useEffect(() => {
    const timer = setTimeout(() => {
      void load();
      if (canEdit)
        void api
          .listContacts(tenantId)
          .then(setContacts)
          .catch(() => setContacts([]));
    }, 0);
    return () => clearTimeout(timer);
  }, [tenantId, load, canEdit]);

  function syncRowsToJson(rows: FieldRow[]) {
    const obj: Record<string, string> = {};
    for (const r of rows) {
      const k = r.key.trim();
      if (k) {
        obj[k] = r.value;
      }
    }
    setFields(JSON.stringify(obj, null, 2));
    setJsonError(null);
  }

  function addFieldRow() {
    if (fieldRows.length >= 20) return;
    const newRows = [
      ...fieldRows,
      { id: `row-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`, key: "", value: "" },
    ];
    setFieldRows(newRows);
    syncRowsToJson(newRows);
  }

  function updateFieldRow(id: string, key: string, value: string) {
    const newRows = fieldRows.map((r) => (r.id === id ? { ...r, key, value } : r));
    setFieldRows(newRows);
    syncRowsToJson(newRows);
  }

  function removeFieldRow(id: string) {
    const newRows = fieldRows.filter((r) => r.id !== id);
    setFieldRows(newRows);
    syncRowsToJson(newRows);
  }

  function handleJsonChange(val: string) {
    setFields(val);
    try {
      const parsed = JSON.parse(val || "{}");
      if (typeof parsed === "object" && parsed !== null && !Array.isArray(parsed)) {
        const rows: FieldRow[] = Object.entries(parsed).map(([k, v], i) => ({
          id: `row-${i}-${Date.now()}`,
          key: k,
          value: typeof v === "object" ? JSON.stringify(v) : String(v ?? ""),
        }));
        setFieldRows(rows);
        setJsonError(null);
      } else {
        setJsonError("Custom fields must be a valid JSON object.");
      }
    } catch (e) {
      setJsonError(e instanceof Error ? e.message : "Invalid JSON syntax");
    }
  }

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    try {
      const custom_fields: Record<string, unknown> = JSON.parse(fields);
      await api.updateContact(tenantId, contactId, {
        display_name: profile.contact.display_name,
        email: profile.contact.email ?? undefined,
        phone: profile.contact.phone ?? undefined,
        stage: profile.contact.stage,
        tags: profile.contact.tags,
        custom_fields,
        consent: profile.contact.consent,
      });
      await load();
      setNotice("Changes saved.");
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not save contact.",
      );
    }
  }
  async function merge() {
    if (!mergeTarget) return;
    try {
      await api.mergeContact(tenantId, contactId, mergeTarget);
      router.push(`/app/${tenantId}/contacts/${mergeTarget}`);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not merge contact.",
      );
    }
  }
  async function erase() {
    try {
      await api.eraseContact(tenantId, contactId, eraseMessages);
      router.push(`/app/${tenantId}/contacts`);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "Could not erase contact.",
      );
    }
  }
  async function scheduleFollowUp(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedConversation || !sendAt) return;
    try {
      await api.createFollowUp(tenantId, {
        conversation_id: selectedConversation,
        contact_id: contactId,
        send_at: new Date(sendAt).toISOString(),
        text: followUpText,
      });
      setFollowUpText("");
      await load();
      setNotice("Changes saved.");
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not schedule follow-up.",
      );
    }
  }
  async function cancelFollowUp(followUpId: string) {
    try {
      await api.cancelFollowUp(tenantId, followUpId);
      await load();
      setNotice("Changes saved.");
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Could not cancel follow-up.",
      );
    }
  }

  if (!profile && !error) return <Loading />;
  const conversations = profile
    ? profile.timeline.filter((item) => item.type === "conversation" && item.id)
    : [];
  return (
    <main className="contact-profile contacts-page">
      <PageHeader
        title={
          profile ? (
            <bdi>{profile.contact.display_name || "Unnamed contact"}</bdi>
          ) : (
            "Contact"
          )
        }
        purpose="Review this contact, update their profile and coordinate follow-ups."
      />
      {error && (
        <Notice
          tone="error"
          message={error}
          scope={profile ? "item" : "page"}
        />
      )}
      {notice && <Notice message={notice} />}
      {profile && (
        <>
          <FormSection
            title="Profile"
            description="Name, contact details, stage and tags."
          >
            <form onSubmit={save} className="contacts-form">
              <Field label="Name">
                {(control) => (
                  <input
                    {...control}
                    dir="auto"
                    disabled={!canEdit}
                    value={profile.contact.display_name}
                    onChange={(e) =>
                      setProfile({
                        ...profile,
                        contact: {
                          ...profile.contact,
                          display_name: e.target.value,
                        },
                      })
                    }
                  />
                )}
              </Field>
              <Field label="Email">
                {(control) => (
                  <input
                    {...control}
                    dir="ltr"
                    disabled={!canEdit}
                    type="email"
                    value={profile.contact.email ?? ""}
                    onChange={(e) =>
                      setProfile({
                        ...profile,
                        contact: {
                          ...profile.contact,
                          email: e.target.value || null,
                        },
                      })
                    }
                  />
                )}
              </Field>
              <Field label="Phone">
                {(control) => (
                  <input
                    {...control}
                    dir="ltr"
                    disabled={!canEdit}
                    value={profile.contact.phone ?? ""}
                    onChange={(e) =>
                      setProfile({
                        ...profile,
                        contact: {
                          ...profile.contact,
                          phone: e.target.value || null,
                        },
                      })
                    }
                  />
                )}
              </Field>
              <Field label="Stage">
                {(control) => (
                  <input
                    {...control}
                    dir="auto"
                    disabled={!canEdit}
                    value={profile.contact.stage}
                    onChange={(e) =>
                      setProfile({
                        ...profile,
                        contact: { ...profile.contact, stage: e.target.value },
                      })
                    }
                  />
                )}
              </Field>
              <Field label="Tags (comma separated)" className="contacts-wide">
                {(control) => (
                  <input
                    {...control}
                    dir="auto"
                    disabled={!canEdit}
                    value={profile.contact.tags.join(", ")}
                    onChange={(e) =>
                      setProfile({
                        ...profile,
                        contact: {
                          ...profile.contact,
                          tags: e.target.value
                            .split(",")
                            .map((tag) => tag.trim())
                            .filter(Boolean),
                        },
                      })
                    }
                  />
                )}
              </Field>
              <div className="contacts-wide">
                <div className="custom-fields-editor">
                  <div className="kv-toolbar">
                    <span className="kv-count">
                      Custom fields · {fieldRows.length} of 20 attributes
                    </span>
                  </div>

                  <div className="kv-list">
                    {fieldRows.length === 0 ? (
                      <div className="kv-empty-hint">
                        No custom attributes set. Add structured properties like company, VIP tier, or order reference without writing JSON.
                      </div>
                    ) : (
                      fieldRows.map((row) => (
                        <div key={row.id} className="kv-row">
                          <input
                            type="text"
                            className="kv-input"
                            placeholder="Attribute name (e.g. company)"
                            disabled={!canEdit}
                            value={row.key}
                            onChange={(e) =>
                              updateFieldRow(row.id, e.target.value, row.value)
                            }
                          />
                          <input
                            type="text"
                            className="kv-input"
                            placeholder="Value (e.g. Acme Corp)"
                            disabled={!canEdit}
                            value={row.value}
                            onChange={(e) =>
                              updateFieldRow(row.id, row.key, e.target.value)
                            }
                          />
                          {canEdit && (
                            <button
                              type="button"
                              className="kv-delete-btn"
                              title="Delete attribute"
                              aria-label={`Delete ${row.key || "attribute"}`}
                              onClick={() => removeFieldRow(row.id)}
                            >
                              <Icon name="trash" size={14} />
                            </button>
                          )}
                        </div>
                      ))
                    )}
                    {canEdit && fieldRows.length < 20 && (
                      <div>
                        <Button
                          variant="quiet"
                          type="button"
                          onClick={addFieldRow}
                        >
                          <Icon name="plus" size={13} /> Add property
                        </Button>
                      </div>
                    )}
                  </div>

                  <details className="raw-json-details" open>
                    <summary className="raw-json-summary">
                      <span>Advanced: Raw JSON Representation (Live sync)</span>
                      <Icon name="code" size={12} />
                    </summary>
                    <div className="raw-json-body">
                      <Field
                        label="Custom fields (JSON, up to 20 keys)"
                        className="contacts-wide"
                      >
                        {(control) => (
                          <textarea
                            {...control}
                            className="contacts-json"
                            dir="auto"
                            disabled={!canEdit}
                            rows={4}
                            value={fields}
                            onChange={(e) => handleJsonChange(e.target.value)}
                          />
                        )}
                      </Field>
                      {jsonError && (
                        <p className="json-syntax-error">⚠️ {jsonError}</p>
                      )}
                    </div>
                  </details>
                </div>
              </div>
              {canEdit && (
                <div className="contacts-wide contacts-actions">
                  <Button type="submit">Save contact</Button>
                </div>
              )}
            </form>
          </FormSection>
          <Card title="Channel identities">
            {profile.identities.length ? (
              <div className="identity-grid">
                {profile.identities.map((identity) => (
                  <div
                    key={`${identity.channel}:${identity.external_id}`}
                    className="identity-card"
                  >
                    <ChannelIcon channel={identity.channel} size={14} />
                    <span>
                      <strong>{identity.channel}</strong>:{" "}
                      <bdi dir="ltr">{identity.external_id}</bdi>
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="muted">No linked channel identities.</p>
            )}
          </Card>
          <ContactChannelLinks tenantId={tenantId} contactId={contactId} />
          <Card title="Timeline">
            {profile.timeline.length ? (
              <>
                <div className="timeline-card-header">
                  <div
                    className="timeline-filters"
                    role="tablist"
                    aria-label="Timeline filters"
                  >
                    <button
                      type="button"
                      className={`timeline-filter-pill ${timelineFilter === "all" ? "is-active" : ""}`}
                      onClick={() => setTimelineFilter("all")}
                    >
                      All ({profile.timeline.length})
                    </button>
                    <button
                      type="button"
                      className={`timeline-filter-pill ${timelineFilter === "conversations" ? "is-active" : ""}`}
                      onClick={() => setTimelineFilter("conversations")}
                    >
                      <Icon name="message-square" size={12} /> Conversations (
                      {
                        profile.timeline.filter(
                          (t) => t.type === "conversation",
                        ).length
                      }
                      )
                    </button>
                    <button
                      type="button"
                      className={`timeline-filter-pill ${timelineFilter === "notes" ? "is-active" : ""}`}
                      onClick={() => setTimelineFilter("notes")}
                    >
                      <Icon name="lock" size={12} /> Notes (
                      {profile.timeline.filter((t) => t.type === "note").length}
                      )
                    </button>
                  </div>
                </div>

                {(() => {
                  const items = profile.timeline.filter((item) => {
                    if (timelineFilter === "conversations")
                      return item.type === "conversation";
                    if (timelineFilter === "notes")
                      return item.type === "note";
                    return true;
                  });

                  if (items.length === 0) {
                    return (
                      <p className="muted">
                        No {timelineFilter} recorded in timeline.
                      </p>
                    );
                  }

                  return (
                    <ol className="timeline-track contacts-timeline">
                      {items.map((item, index) => {
                        const convoId = item.id ?? item.conversation_id;
                        if (item.type === "conversation") {
                          const channelName = item.channel ?? "website";
                          const targetHref = convoId
                            ? `/app/${tenantId}/inbox/${convoId}`
                            : `/app/${tenantId}/conversations`;

                          return (
                            <li
                              key={`timeline-convo-${convoId ?? index}`}
                              className="timeline-row"
                            >
                              <div className="timeline-marker-wrapper">
                                <span
                                  className={`timeline-node is-${channelName}`}
                                >
                                  <ChannelIcon
                                    channel={channelName}
                                    size={15}
                                  />
                                </span>
                              </div>
                              <div className="timeline-entry">
                                <Link
                                  href={targetHref}
                                  className="timeline-bubble-link"
                                  title="Open conversation in inbox"
                                >
                                  <div className="timeline-meta-bar">
                                    <div className="timeline-meta-left">
                                      <span className="timeline-channel-tag">
                                        <ChannelIcon
                                          channel={channelName}
                                          size={13}
                                        />
                                        {channelName} conversation
                                      </span>
                                      {item.status && (
                                        <span
                                          className="timeline-status-pill"
                                          data-status={item.status}
                                        >
                                          {item.status.replace(/_/g, " ")}
                                        </span>
                                      )}
                                    </div>
                                    <time
                                      className="timeline-timestamp"
                                      dateTime={item.created_at}
                                    >
                                      {new Date(
                                        item.created_at,
                                      ).toLocaleString()}
                                    </time>
                                  </div>
                                  <div className="timeline-cta-row">
                                    <span className="timeline-convo-id">
                                      Conversation #{convoId || "latest"}
                                    </span>
                                    <span className="timeline-action-hint">
                                      Open in inbox{" "}
                                      <Icon name="external" size={12} />
                                    </span>
                                  </div>
                                </Link>
                              </div>
                            </li>
                          );
                        }

                        return (
                          <li
                            key={`timeline-note-${index}`}
                            className="timeline-row"
                          >
                            <div className="timeline-marker-wrapper">
                              <span className="timeline-node is-note">
                                <Icon name="lock" size={13} />
                              </span>
                            </div>
                            <div className="timeline-entry">
                              <div className="timeline-bubble-note">
                                <div className="timeline-meta-bar">
                                  <div className="timeline-meta-left">
                                    <span className="timeline-note-badge">
                                      <Icon name="lock" size={11} /> Internal note
                                    </span>
                                  </div>
                                  <time
                                    className="timeline-timestamp"
                                    dateTime={item.created_at}
                                  >
                                    {new Date(
                                      item.created_at,
                                    ).toLocaleString()}
                                  </time>
                                </div>
                                <bdi dir="auto" className="timeline-note-text">
                                  {item.text}
                                </bdi>
                              </div>
                            </div>
                          </li>
                        );
                      })}
                    </ol>
                  );
                })()}
              </>
            ) : (
              <p className="muted">No conversations or notes.</p>
            )}
          </Card>
          <Card title="Website follow-ups">
            {canEdit && conversations.length > 0 && (
              <form onSubmit={scheduleFollowUp} className="contacts-form">
                <Field label="Conversation">
                  {(control) => (
                    <select
                      {...control}
                      aria-label="Conversation"
                      required
                      value={selectedConversation}
                      onChange={(e) => setSelectedConversation(e.target.value)}
                    >
                      <option value="">Choose conversation</option>
                      {conversations.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.channel} · {item.status} ·{" "}
                          {new Date(item.created_at).toLocaleDateString()}
                        </option>
                      ))}
                    </select>
                  )}
                </Field>
                <Field label="Send after">
                  {(control) => (
                    <input
                      {...control}
                      type="datetime-local"
                      required
                      value={sendAt}
                      onChange={(e) => setSendAt(e.target.value)}
                    />
                  )}
                </Field>
                <Field label="Message" className="contacts-wide">
                  {(control) => (
                    <textarea
                      {...control}
                      dir="auto"
                      required
                      minLength={1}
                      maxLength={4000}
                      value={followUpText}
                      onChange={(e) => setFollowUpText(e.target.value)}
                    />
                  )}
                </Field>
                <div className="contacts-wide contacts-actions">
                  <Button type="submit">Schedule follow-up</Button>
                </div>
              </form>
            )}
            {followUps.length > 0 ? (
              <ul className="contacts-list contacts-followups">
                {followUps.map((followUp) => (
                  <li key={followUp.id}>
                    <span>
                      {followUp.status} ·{" "}
                      {new Date(followUp.send_at).toLocaleString()} ·{" "}
                      <bdi dir="auto">{followUp.text}</bdi>
                    </span>{" "}
                    {canEdit &&
                      ["scheduled", "ready"].includes(followUp.status) && (
                        <Button
                          variant="quiet"
                          onClick={() => void cancelFollowUp(followUp.id)}
                        >
                          Cancel
                        </Button>
                      )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No follow-ups scheduled for this contact.</p>
            )}
            <p className="field-hint">
              Website follow-ups appear in the visitor’s thread when the widget
              next loads the conversation. No message is pushed.
            </p>
          </Card>
          {roleSatisfies(role, "admin") && (
            <Card title="Merge contacts">
              <div className="contacts-form">
                <Field label="Move this contact into" className="contacts-wide">
                  {(control) => (
                    <select
                      {...control}
                      value={mergeTarget}
                      onChange={(e) => setMergeTarget(e.target.value)}
                    >
                      <option value="">Choose contact</option>
                      {contacts
                        .filter((item) => item.id !== contactId)
                        .map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.display_name ||
                              item.email ||
                              item.phone ||
                              item.id}
                          </option>
                        ))}
                    </select>
                  )}
                </Field>
                <div className="contacts-wide contacts-actions">
                  <Button disabled={!mergeTarget} onClick={() => void merge()}>
                    Merge into selected contact
                  </Button>
                </div>
              </div>
            </Card>
          )}
          {canErase && (
            <Card title="Erase contact" className="danger-zone">
              <p>
                Deletes the contact and its channel identities. You can also
                erase conversation messages.
              </p>
              <div className="contacts-actions">
                <Button
                  variant="danger"
                  onClick={() => eraseDialog.current?.showModal()}
                >
                  Erase contact
                </Button>
              </div>
              <dialog
                ref={eraseDialog}
                className="ui-dialog contacts-dialog"
                aria-labelledby="erase-contact-title"
              >
                <h2 id="erase-contact-title">Erase this contact?</h2>
                <p>The contact and its channel identities will be removed.</p>
                <label className="check-control">
                  <input
                    type="checkbox"
                    checked={eraseMessages}
                    onChange={(event) => setEraseMessages(event.target.checked)}
                  />
                  Also erase messages in this contact’s conversations
                </label>
                <div className="action-row">
                  <button
                    type="button"
                    className="quiet-button"
                    autoFocus
                    onClick={() => eraseDialog.current?.close()}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="danger-button"
                    onClick={() => {
                      eraseDialog.current?.close();
                      void erase();
                    }}
                  >
                    Confirm erasure
                  </button>
                </div>
              </dialog>
            </Card>
          )}
        </>
      )}
    </main>
  );
}
