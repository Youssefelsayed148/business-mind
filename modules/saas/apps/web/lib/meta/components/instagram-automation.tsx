"use client";

import { useState, type FormEvent } from "react";

import { Button, Card, Field, Notice, StatusBadge, Switch } from "../../ui";
import {
  updateAutomation,
  type AutomationDetail,
  type AutomationInput,
} from "../automations";
import { META_COPY } from "../copy";
import { InstagramMediaList } from "./instagram";

import "@/app/meta-instagram.css";

const COPY = META_COPY.instagramAutomation;

/** Received comments of one automation by outcome, with plain labels (incl. prompt_sent). */
export function AutomationCommentOutcomes({
  comments,
}: {
  comments: Record<string, number>;
}) {
  const rows = Object.entries(comments).filter(([, count]) => count > 0);
  return (
    <Card title={COPY.comments}>
      {rows.length === 0 ? (
        <p className="muted">{COPY.commentsEmpty}</p>
      ) : (
        <dl className="meta-ig-facts" data-testid="automation-comment-outcomes">
          {rows.map(([status, count]) => (
            <div key={status} data-testid={`automation-comments-${status}`}>
              <dt>
                <StatusBadge value={status}>
                  {META_COPY.commentStatus[status] ?? status.replace(/_/g, " ")}
                </StatusBadge>
              </dt>
              <dd>{count}</dd>
            </div>
          ))}
        </dl>
      )}
    </Card>
  );
}

function text(value: string | null | undefined): string {
  return value ?? "";
}

function errorText(caught: unknown): string {
  return caught instanceof Error && caught.message
    ? caught.message
    : "The change could not be saved.";
}

/**
 * Instagram-only settings of a comment automation (D5b fields): the post it answers on
 * (picked from the account's posts), instant DM or the follow gate (a card asking the
 * commenter to follow first, with title, text and profile link), and an optional public
 * reply under the comment. Managers edit; everyone else reads.
 */
export function InstagramAutomationSettings({
  tenantId,
  automation,
  canManage,
  onSaved,
}: {
  tenantId: string;
  automation: AutomationDetail;
  canManage: boolean;
  onSaved: () => void;
}) {
  const [scope, setScope] = useState(automation.target_scope);
  const [post, setPost] = useState({
    id: automation.target_post_id,
    label: automation.target_post_label,
    url: automation.target_post_url,
  });
  const [mode, setMode] = useState(automation.delivery_mode);
  const [reply, setReply] = useState(automation.comment_reply_enabled);
  const [picking, setPicking] = useState(false);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<{ tone: "info" | "error"; text: string } | null>(
    null,
  );

  const postText = post.id
    ? post.label || post.id
    : COPY.postNone;

  if (!canManage) {
    return (
      <Card title={COPY.delivery} data-testid="automation-instagram">
        <dl className="meta-ig-facts">
          <div>
            <dt>{COPY.post}</dt>
            <dd dir="auto">
              {automation.target_scope === "any_post" ? COPY.postAny : postText}
            </dd>
          </div>
          <div>
            <dt>{COPY.deliveryMode}</dt>
            <dd data-testid="automation-delivery-mode">
              {COPY.mode[automation.delivery_mode] ?? automation.delivery_mode}
            </dd>
          </div>
          {automation.delivery_mode === "follow_prompt" && (
            <div>
              <dt>{COPY.followTitle}</dt>
              <dd dir="auto">{text(automation.follow_prompt_title)}</dd>
            </div>
          )}
          <div>
            <dt>{COPY.commentReply}</dt>
            <dd dir="auto">
              {automation.comment_reply_enabled
                ? text(automation.comment_reply_text)
                : "Off"}
            </dd>
          </div>
        </dl>
      </Card>
    );
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "").trim();
    const input: AutomationInput = {
      target_scope: scope,
      delivery_mode: mode,
      comment_reply_enabled: reply,
      comment_reply_text: reply ? read("comment_reply_text") || null : null,
    };
    if (scope === "specific_post") {
      input.target_post_id = post.id;
      input.target_post_label = post.label;
      input.target_post_url = post.url;
    }
    if (mode === "follow_prompt") {
      input.follow_prompt_title = read("follow_prompt_title") || null;
      input.follow_prompt_description = read("follow_prompt_description") || null;
      input.follow_prompt_profile_url = read("follow_prompt_profile_url") || null;
    }
    setSaving(true);
    setNote(null);
    try {
      await updateAutomation(tenantId, automation.id, input);
      setNote({ tone: "info", text: COPY.saved });
      onSaved();
    } catch (caught) {
      setNote({ tone: "error", text: errorText(caught) });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card title={COPY.delivery} data-testid="automation-instagram">
      <p className="muted">{COPY.deliveryPurpose}</p>
      {note && (
        <div data-testid="automation-instagram-note">
          <Notice message={note.text} tone={note.tone} scope="item" />
        </div>
      )}
      <form className="meta-ig-form" onSubmit={save} data-testid="automation-instagram-form">
        <Field label={COPY.post}>
          {(control) => (
            <select
              {...control}
              data-testid="automation-post-scope"
              value={scope}
              onChange={(event) =>
                setScope(event.target.value as typeof scope)
              }
            >
              <option value="any_post">{COPY.postAny}</option>
              <option value="specific_post">{COPY.postSpecific}</option>
            </select>
          )}
        </Field>
        {scope === "specific_post" && (
          <div className="meta-ig-form">
            <p dir="auto" data-testid="automation-post-chosen">
              {postText}
            </p>
            <div className="action-row">
              <Button
                variant="quiet"
                data-testid="automation-post-pick"
                onClick={() => setPicking((value) => !value)}
              >
                {COPY.postChoose}
              </Button>
            </div>
            {picking && (
              <InstagramMediaList
                tenantId={tenantId}
                accountId={automation.account_id}
                onPick={(media) => {
                  setPost({
                    id: media.media_id,
                    label: (media.label || media.caption || media.media_id).slice(0, 255),
                    url: media.permalink,
                  });
                  setPicking(false);
                }}
              />
            )}
          </div>
        )}
        <Field label={COPY.deliveryMode} hint={COPY.modeHint}>
          {(control) => (
            <select
              {...control}
              data-testid="automation-delivery-mode"
              value={mode}
              onChange={(event) => setMode(event.target.value as typeof mode)}
            >
              <option value="instant">{COPY.mode.instant}</option>
              <option value="follow_prompt">{COPY.mode.follow_prompt}</option>
            </select>
          )}
        </Field>
        {mode === "follow_prompt" && (
          <>
            <p className="muted">{COPY.followRequired}</p>
            <Field label={COPY.followTitle}>
              {(control) => (
                <input
                  {...control}
                  name="follow_prompt_title"
                  maxLength={255}
                  dir="auto"
                  data-testid="automation-follow-title"
                  defaultValue={text(automation.follow_prompt_title)}
                />
              )}
            </Field>
            <Field label={COPY.followDescription}>
              {(control) => (
                <textarea
                  {...control}
                  name="follow_prompt_description"
                  maxLength={1000}
                  dir="auto"
                  data-testid="automation-follow-description"
                  defaultValue={text(automation.follow_prompt_description)}
                />
              )}
            </Field>
            <Field label={COPY.followProfileUrl} hint={COPY.followProfileHint}>
              {(control) => (
                <input
                  {...control}
                  name="follow_prompt_profile_url"
                  type="url"
                  maxLength={2000}
                  data-testid="automation-follow-url"
                  defaultValue={text(automation.follow_prompt_profile_url)}
                />
              )}
            </Field>
          </>
        )}
        <Switch
          checked={reply}
          onChange={setReply}
          label={COPY.commentReply}
          data-testid="automation-comment-reply"
        />
        {reply && (
          <Field label={COPY.commentReplyText} hint={COPY.commentReplyHint}>
            {(control) => (
              <input
                {...control}
                name="comment_reply_text"
                maxLength={1000}
                dir="auto"
                data-testid="automation-comment-reply-text"
                defaultValue={text(automation.comment_reply_text)}
              />
            )}
          </Field>
        )}
        <div className="action-row">
          <Button type="submit" disabled={saving} data-testid="automation-instagram-save">
            {saving ? COPY.saving : COPY.save}
          </Button>
        </div>
      </form>
    </Card>
  );
}
