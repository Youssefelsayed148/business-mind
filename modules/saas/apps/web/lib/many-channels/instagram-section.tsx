"use client";

import { useState } from "react";

import { ChannelIcon } from "@/lib/channel-icon";
import { manyRequest, type ManyScope } from "@/lib/many";
import { Button, ConfirmAction, Empty, StatusBadge } from "@/lib/ui";

import type { ChannelNote } from "./connect-buttons";
import { formatWhen, type OrgChannelAccount } from "./types";

const HEALTH_TEXT: Record<OrgChannelAccount["health"], string> = {
  healthy: "Connected",
  needs_reconnect: "Needs reconnecting",
  disconnected: "Disconnected",
  erasing: "Being deleted",
};

/**
 * Instagram accounts of one organization (W3). Reads for everyone with channel access; Admin
 * connects, reconnects, switches AI on or off and disconnects. Many answers for this
 * workspace only and refuses the rest again.
 */
export function InstagramSection({
  scope,
  accounts,
  canConnect,
  canDisconnect,
  onChanged,
  onNote,
}: {
  scope: ManyScope;
  accounts: OrgChannelAccount[];
  canConnect: boolean;
  canDisconnect: boolean;
  onChanged: () => void;
  onNote: (note: ChannelNote) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);

  async function startOAuth(path: string, method: "GET" | "POST", id: string) {
    setBusy(id);
    try {
      const out = await manyRequest<{ oauth_url?: string }>(scope, method, path);
      if (!out.oauth_url) throw new Error("No connection address came back.");
      window.location.assign(out.oauth_url);
    } catch (caught) {
      onNote({
        tone: "error",
        text:
          caught instanceof Error && caught.message
            ? caught.message
            : "Could not start the Instagram connection.",
      });
      setBusy(null);
    }
  }

  async function run(
    id: string,
    action: () => Promise<unknown>,
    done: string,
    failed: string,
  ) {
    setBusy(id);
    try {
      await action();
      onNote({ tone: "info", text: done });
      onChanged();
    } catch (caught) {
      onNote({
        tone: "error",
        text: caught instanceof Error && caught.message ? caught.message : failed,
      });
    } finally {
      setBusy(null);
    }
  }

  const connectButton = canConnect ? (
    <Button
      data-testid="connect-instagram"
      disabled={busy === "connect"}
      onClick={() => void startOAuth("org-channels/instagram/connect/start", "GET", "connect")}
    >
      Connect Instagram
    </Button>
  ) : null;

  return (
    <section
      className="mc-section"
      data-testid="section-instagram"
      aria-label="Instagram accounts"
    >
      <header className="mc-section-head">
        <div className="mc-section-title">
          <span className="mc-channel-tile" data-channel="instagram" aria-hidden="true">
            <ChannelIcon channel="instagram" size={20} />
          </span>
          <div>
            <h2>Instagram accounts</h2>
            <p className="muted">
              Comment-to-message campaigns and AI replies for connected Instagram business accounts.
            </p>
          </div>
        </div>
        {accounts.length > 0 && connectButton}
      </header>

      {accounts.length === 0 ? (
        <div data-testid="empty-instagram">
          <Empty>No Instagram accounts connected yet.</Empty>
          {connectButton && <div className="mc-empty-action">{connectButton}</div>}
        </div>
      ) : (
        <ul className="mc-list">
          {accounts.map((account) => {
            const id = account.id;
            const label = account.name || "Instagram account";
            const healthy = account.health === "healthy";
            return (
              <li key={id} className="mc-account" data-testid={`account-instagram-${id}`}>
                <div className="mc-account-row">
                  <span className="mc-channel-tile is-small" data-channel="instagram" aria-hidden="true">
                    <ChannelIcon channel="instagram" size={16} />
                  </span>
                  <div className="mc-account-name">
                    <strong dir="auto">{label}</strong>
                    <span className="muted">Last active: {formatWhen(account.updated_at)}</span>
                  </div>
                  <StatusBadge
                    value={HEALTH_TEXT[account.health]}
                    tone={healthy ? "success" : "warning"}
                  />
                  <div className="mc-account-actions">
                    {canConnect && account.health !== "disconnected" && account.health !== "erasing" && (
                      <Button
                        variant="quiet"
                        data-testid={`toggle-ai-${id}`}
                        disabled={busy === id}
                        onClick={() =>
                          void run(
                            id,
                            () =>
                              manyRequest(
                                scope,
                                "PATCH",
                                `org-channels/instagram/accounts/${encodeURIComponent(id)}/ai-settings`,
                                { ai_enabled: !account.ai.enabled },
                              ),
                            account.ai.enabled ? "AI replies turned off." : "AI replies turned on.",
                            "Could not change the AI setting.",
                          )
                        }
                      >
                        {account.ai.enabled ? "Turn AI off" : "Turn AI on"}
                      </Button>
                    )}
                    {canConnect && account.health === "needs_reconnect" && (
                      <Button
                        data-testid={`reconnect-${id}`}
                        disabled={busy === id}
                        onClick={() =>
                          void startOAuth(
                            `org-channels/instagram/accounts/${encodeURIComponent(id)}/reconnect`,
                            "POST",
                            id,
                          )
                        }
                      >
                        Reconnect
                      </Button>
                    )}
                    {canDisconnect && (
                      <ConfirmAction
                        testId={`disconnect-${id}`}
                        title={`Disconnect ${label}?`}
                        description="The account stops receiving and sending messages here and its active campaigns pause. You can connect it again later."
                        confirmLabel="Disconnect"
                        disabled={account.health === "disconnected" || busy === id}
                        onConfirm={() =>
                          void run(
                            id,
                            () =>
                              manyRequest(
                                scope,
                                "DELETE",
                                `org-channels/instagram/accounts/${encodeURIComponent(id)}`,
                              ),
                            "Instagram account disconnected.",
                            "Could not disconnect the account.",
                          )
                        }
                      >
                        Disconnect
                      </ConfirmAction>
                    )}
                    {!canConnect && !canDisconnect && <span className="muted">Read only</span>}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
