"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { Empty, Loading, Notice } from "../../ui";
import { META_COPY } from "../copy";
import type { MetaResourceState } from "../hooks";
import type { MetaFailure } from "../types";

import "@/app/meta-shell.css";

/** Loading state: skeleton plus a status line for screen readers. */
export function MetaLoading({ label = META_COPY.states.loading }: { label?: string }) {
  return (
    <div data-testid="meta-state-loading">
      <Loading label={label} />
    </div>
  );
}

/** Empty state: one sentence and, when the role may act, one action. */
export function MetaEmpty({
  message = META_COPY.states.empty,
  action,
  testId = "meta-state-empty",
}: {
  message?: string;
  action?: ReactNode;
  testId?: string;
}) {
  return (
    <div className="meta-empty" data-testid={testId}>
      <Empty>{message}</Empty>
      {action && <div className="meta-empty-action">{action}</div>}
    </div>
  );
}

/**
 * Failure state. Forbidden and not-available are page states (say why, link home);
 * session links to sign-in; unavailable and error offer a retry when `onRetry` is given.
 */
export function MetaFailureView({
  failure,
  onRetry,
  homeHref = "/app",
}: {
  failure: MetaFailure;
  onRetry?: () => void;
  homeHref?: string;
}) {
  const message = META_COPY.failure[failure];
  const testId = `meta-state-${failure}`;
  if (failure === "forbidden" || failure === "not_available") {
    return (
      <div className="meta-failure" data-testid={testId}>
        <Notice message={message} scope="item" />
        <p>
          <Link href={homeHref}>{META_COPY.states.goBack}</Link>
        </p>
      </div>
    );
  }
  if (failure === "session") {
    return (
      <div className="meta-failure" data-testid={testId}>
        <Notice message={message} scope="item" />
        <p>
          <Link href="/login">{META_COPY.states.signIn}</Link>
        </p>
      </div>
    );
  }
  return (
    <div className="meta-failure" data-testid={testId}>
      <Notice
        message={message}
        tone="error"
        onRetry={onRetry}
        retryLabel={META_COPY.states.retry}
        scope={onRetry ? "page" : "item"}
      />
    </div>
  );
}

/**
 * Render a `MetaResourceState`: loading, failed (forbidden, not available, session,
 * unavailable, error), empty (when `isEmpty` says so) or the ready content.
 */
export function MetaStateView<T>({
  state,
  onRetry,
  homeHref,
  loadingLabel,
  isEmpty,
  emptyMessage,
  emptyAction,
  children,
}: {
  state: MetaResourceState<T>;
  onRetry?: () => void;
  homeHref?: string;
  loadingLabel?: string;
  isEmpty?: (data: T) => boolean;
  emptyMessage?: string;
  emptyAction?: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (state.kind === "loading") return <MetaLoading label={loadingLabel} />;
  if (state.kind === "failed")
    return (
      <MetaFailureView
        failure={state.failure}
        onRetry={onRetry}
        homeHref={homeHref}
      />
    );
  if (isEmpty?.(state.data))
    return <MetaEmpty message={emptyMessage} action={emptyAction} />;
  return <>{children(state.data)}</>;
}
