"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import * as api from "./api";
import { ChannelIcon, ChannelPill } from "./channel-icon";
import { Icon } from "./icons";
import { StatusBadge } from "./ui";

export interface QuickConversationDialogProps {
  tenantId: string;
  conversation: api.InboxConversation | null;
  isOpen: boolean;
  onClose: () => void;
  onUpdateConversation?: (
    id: string,
    updated: Partial<api.InboxConversation>,
  ) => void;
}

export function QuickConversationDialog({
  tenantId,
  conversation,
  isOpen,
  onClose,
  onUpdateConversation,
}: QuickConversationDialogProps) {
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (isOpen) {
      const timer = setTimeout(() => {
        textareaRef.current?.focus();
      }, 60);
      return () => clearTimeout(timer);
    }
  }, [isOpen]);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && isOpen) {
        onClose();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !conversation) return null;

  const contactName = conversation.contact_name?.trim() || "Visitor";
  const isHuman = conversation.mode === "human";
  const isResolved = conversation.status === "resolved";

  async function handleTakeover() {
    if (!conversation) return;
    setBusy(true);
    setError(null);
    try {
      await api.inboxAction(tenantId, conversation.id, "takeover");
      onUpdateConversation?.(conversation.id, {
        mode: "human",
        status:
          conversation.status === "waiting_human"
            ? "open"
            : conversation.status,
      });
      setSuccess("Taken over successfully! You are now in human control.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Takeover failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSendReply() {
    if (!conversation || !reply.trim()) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      // If still in AI mode, taking over first ensures proper human routing
      if (!isHuman) {
        await api.inboxAction(tenantId, conversation.id, "takeover");
      }
      const res = await api.sendAgentReply(
        tenantId,
        conversation.id,
        reply.trim(),
      );
      onUpdateConversation?.(conversation.id, {
        mode: "human",
        last_message: res.message.text,
        last_message_at: res.message.created_at,
        unread_count: 0,
      });
      setReply("");
      setSuccess("Reply sent directly to visitor!");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send reply.");
    } finally {
      setBusy(false);
    }
  }

  async function handleResolve() {
    if (!conversation) return;
    setBusy(true);
    setError(null);
    try {
      await api.inboxAction(tenantId, conversation.id, "resolve");
      onUpdateConversation?.(conversation.id, { status: "resolved" });
      setSuccess("Conversation marked as resolved.");
      setTimeout(() => {
        onClose();
      }, 700);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="quick-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="quick-dialog-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="quick-dialog-panel">
        {/* Header */}
        <div className="quick-dialog-header">
          <div className="quick-dialog-title-meta">
            <div className="quick-dialog-avatar-wrap">
              <span className="quick-dialog-avatar" aria-hidden="true">
                {contactName.charAt(0).toUpperCase()}
              </span>
              <span
                className="quick-dialog-channel-dot"
                data-channel={conversation.channel}
                title={conversation.channel}
              >
                <ChannelIcon channel={conversation.channel} size={11} />
              </span>
            </div>
            <div>
              <h3 id="quick-dialog-title" className="quick-dialog-title" dir="auto">
                {contactName}
              </h3>
              <div className="quick-dialog-badges">
                <ChannelPill channel={conversation.channel} />
                <StatusBadge value={conversation.status} />
                <span
                  className={`quick-mode-pill ${isHuman ? "is-human" : "is-ai"}`}
                >
                  <Icon name={isHuman ? "user-check" : "bot"} size={11} />
                  <span>{isHuman ? "Human Agent" : "AI Mode"}</span>
                </span>
              </div>
            </div>
          </div>
          <button
            type="button"
            className="icon-button quick-dialog-close"
            aria-label="Close quick reply"
            onClick={onClose}
          >
            <Icon name="close" size={16} />
          </button>
        </div>

        {/* Visitor's Latest Message context */}
        <div className="quick-dialog-context">
          <span className="quick-context-label">Latest visitor message:</span>
          <div className="quick-message-bubble" dir="auto">
            {conversation.last_message || "No message content"}
          </div>
        </div>

        {/* Notices */}
        {error && <div className="quick-dialog-alert is-error">{error}</div>}
        {success && <div className="quick-dialog-alert is-success">{success}</div>}

        {/* Mode Notice & Quick Takeover */}
        {!isHuman && !isResolved && (
          <div className="quick-takeover-banner">
            <div className="quick-takeover-text">
              <Icon name="sparkle" size={14} />
              <span>AI is managing this chat. Click to take over live:</span>
            </div>
            <button
              type="button"
              className="quick-takeover-action-btn"
              disabled={busy}
              onClick={() => void handleTakeover()}
            >
              <Icon name="user-check" size={13} />
              <span>Take over now</span>
            </button>
          </div>
        )}

        {/* Reply Composer */}
        <div className="quick-dialog-composer">
          <label htmlFor="quick-reply-text" className="quick-composer-label">
            Quick reply without leaving:
          </label>
          <textarea
            id="quick-reply-text"
            ref={textareaRef}
            className="quick-composer-textarea"
            placeholder={
              isHuman
                ? `Write your message to ${contactName}...`
                : `Writing a reply will take over from AI and message ${contactName}...`
            }
            rows={3}
            dir="auto"
            value={reply}
            disabled={busy || isResolved}
            onChange={(e) => setReply(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void handleSendReply();
              }
            }}
          />
          <div className="quick-composer-hints">
            <small>Press Ctrl+Enter or Cmd+Enter to send</small>
          </div>
        </div>

        {/* Footer Actions */}
        <div className="quick-dialog-footer">
          <Link
            href={`/app/${tenantId}/inbox/${conversation.id}`}
            className="quick-open-inbox-link"
            onClick={onClose}
          >
            <Icon name="external" size={13} />
            <span>Open full thread in inbox</span>
          </Link>
          <div className="quick-dialog-button-group">
            {!isResolved && (
              <button
                type="button"
                className="quick-quiet-btn"
                disabled={busy}
                onClick={() => void handleResolve()}
              >
                Resolve
              </button>
            )}
            <button
              type="button"
              className="quick-primary-btn"
              disabled={busy || !reply.trim() || isResolved}
              onClick={() => void handleSendReply()}
            >
              <Icon name="mail" size={13} />
              <span>Send reply</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
