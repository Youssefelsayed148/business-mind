"use client";

import { useState } from "react";

import { Icon } from "../../icons";
import { Button, Notice } from "../../ui";
import { MetaError, metaFailureKind } from "../client";
import { META_COPY } from "../copy";
import type { MetaFailure, MetaPlatform } from "../types";

import "@/app/meta-shell.css";

/**
 * Starts one channel's connect flow. The lane passes `onConnect` (open Meta's dialog,
 * call its native start/callback routes); this component owns the busy, failed and
 * forbidden states. A role that may not connect sees why instead of a dead button.
 */
export function MetaConnectButton({
  platform,
  onConnect,
  allowed = true,
  disabled = false,
  onFailure,
}: {
  platform: MetaPlatform;
  /** Resolves when the connection is done; throws (ideally a MetaError) when it fails. */
  onConnect: () => Promise<void>;
  /** False for roles that may only read: shows the forbidden note, no button. */
  allowed?: boolean;
  disabled?: boolean;
  onFailure?: (failure: MetaFailure) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<MetaFailure | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const label = META_COPY.platform[platform];
  const testId = `meta-connect-${platform}`;

  if (!allowed) {
    return (
      <p className="meta-connect-forbidden muted" data-testid={`${testId}-forbidden`}>
        <Icon name="shield" size={14} />
        <span>{META_COPY.connect.forbidden}</span>
      </p>
    );
  }

  async function start() {
    if (busy) return;
    setBusy(true);
    setFailure(null);
    setCode(null);
    try {
      await onConnect();
    } catch (caught: unknown) {
      const kind = metaFailureKind(caught);
      setFailure(kind);
      setCode(caught instanceof MetaError ? caught.code : null);
      onFailure?.(kind);
    } finally {
      setBusy(false);
    }
  }

  const reason = code ? META_COPY.connect.reasons[code] : undefined;
  const message =
    failure === "forbidden"
      ? META_COPY.connect.forbidden
      : failure === "session"
        ? META_COPY.failure.session
        : reason
          ? reason(META_COPY.connect.thing[platform] ?? label)
          : META_COPY.connect.failed(label);

  return (
    <div className="meta-connect">
      <Button
        onClick={start}
        disabled={disabled || busy}
        aria-busy={busy || undefined}
        data-testid={testId}
      >
        {busy ? META_COPY.connect.busy(label) : META_COPY.connect.idle(label)}
      </Button>
      {failure && (
        <div data-testid={`${testId}-error`}>
          <Notice message={message} tone="error" scope="item" />
        </div>
      )}
    </div>
  );
}
