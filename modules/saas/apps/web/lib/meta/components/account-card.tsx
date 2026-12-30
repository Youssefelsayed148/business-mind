"use client";

import { useId, type ReactNode } from "react";

import { ChannelIcon } from "../../channel-icon";
import { META_COPY } from "../copy";
import type { MetaResourceState } from "../hooks";
import type { MetaAccount, MetaPlatform } from "../types";
import { MetaStateView } from "./states";
import { MetaHealthBadge } from "./status";

import "@/app/meta-shell.css";

/** ChannelIcon names Facebook "messenger". */
function iconChannel(platform: MetaPlatform): string {
  return platform === "facebook" ? "messenger" : platform;
}

/** One channel account: platform icon, name, Meta id, health and an actions slot. */
export function MetaAccountCard({
  account,
  actions,
}: {
  account: MetaAccount;
  /** Buttons for this account; pass none for roles that may only read. */
  actions?: ReactNode;
}) {
  const headingId = useId();
  const platform = META_COPY.platform[account.platform] ?? account.platform;
  return (
    <article
      className="meta-account"
      aria-labelledby={headingId}
      data-testid={`meta-account-${account.id}`}
      data-platform={account.platform}
    >
      <span
        className="meta-account-icon"
        data-platform={account.platform}
        aria-hidden="true"
      >
        <ChannelIcon channel={iconChannel(account.platform)} size={22} />
      </span>
      <div className="meta-account-name">
        <h3 id={headingId}>{account.display_name}</h3>
        <p className="muted">
          {platform}
          <span aria-hidden="true"> · </span>
          <span className="meta-account-id">
            {META_COPY.account.externalId} <bdi>{account.external_id}</bdi>
          </span>
        </p>
      </div>
      <MetaHealthBadge status={account.status} />
      {actions && <div className="meta-account-actions">{actions}</div>}
    </article>
  );
}

/** Heading of one channel section: brand tile, name, purpose and the section's main action. */
export function MetaSectionHead({
  platform,
  titleId,
  title,
  purpose,
  action,
}: {
  platform: MetaPlatform;
  titleId: string;
  title: string;
  purpose: string;
  action?: ReactNode;
}) {
  return (
    <header className="meta-section-head">
      <span className="meta-account-icon" data-platform={platform} aria-hidden="true">
        <ChannelIcon channel={iconChannel(platform)} size={22} />
      </span>
      <div className="meta-section-title">
        <h2 id={titleId}>{title}</h2>
        <p className="muted">{purpose}</p>
      </div>
      {action && <div className="meta-section-action">{action}</div>}
    </header>
  );
}

/**
 * The accounts of a tenant with every state: loading, failed, empty (optionally for one
 * platform, with one action) and the list of cards.
 */
export function MetaAccountList({
  state,
  onRetry,
  platform,
  emptyAction,
  renderActions,
  homeHref,
}: {
  state: MetaResourceState<MetaAccount[]>;
  onRetry?: () => void;
  /** Show only this platform's accounts. */
  platform?: MetaPlatform;
  /** The one action of the empty state (usually a connect button), when the role may. */
  emptyAction?: ReactNode;
  renderActions?: (account: MetaAccount) => ReactNode;
  homeHref?: string;
}) {
  const filtered: MetaResourceState<MetaAccount[]> =
    state.kind === "ready" && platform
      ? {
          kind: "ready",
          data: state.data.filter((account) => account.platform === platform),
        }
      : state;
  const label = platform ? META_COPY.platform[platform] : undefined;
  return (
    <MetaStateView
      state={filtered}
      onRetry={onRetry}
      homeHref={homeHref}
      isEmpty={(accounts) => accounts.length === 0}
      emptyMessage={
        label ? META_COPY.states.emptyPlatform(label) : META_COPY.states.empty
      }
      emptyAction={emptyAction}
    >
      {(accounts) => (
        <ul
          className="meta-account-list"
          aria-label={label ? META_COPY.account.listLabel(label) : undefined}
        >
          {accounts.map((account) => (
            <li key={account.id}>
              <MetaAccountCard
                account={account}
                actions={renderActions?.(account)}
              />
            </li>
          ))}
        </ul>
      )}
    </MetaStateView>
  );
}
