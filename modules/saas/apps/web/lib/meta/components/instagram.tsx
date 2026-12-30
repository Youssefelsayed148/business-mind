"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { orgRoleSatisfies } from "../../org-role";
import {
  Button,
  Card,
  ConfirmAction,
  Field,
  LinkButton,
  Notice,
  StatusPill,
  Switch,
  type StatusTone,
} from "../../ui";
import { useOrgRole } from "../../use-org-role";
import { MetaError, metaFailureKind } from "../client";
import { META_COPY } from "../copy";
import { useMetaNative, useMetaResource } from "../hooks";
import {
  disconnectInstagramAccount,
  finishInstagramConnect,
  getInstagramAccount,
  hardDeleteInstagramAccount,
  instagramAsAccount,
  listInstagramAccounts,
  listInstagramMedia,
  setInstagramAi,
  startInstagramConnect,
  takePendingInstagramConnect,
} from "../instagram";
import type {
  InstagramAccount,
  InstagramConnectResult,
  InstagramLoginMode,
  InstagramMedia,
  MetaFailure,
} from "../types";
import { MetaAccountCard, MetaSectionHead } from "./account-card";
import { MetaConnectButton } from "./connect-button";
import { MetaFailureView, MetaLoading, MetaStateView } from "./states";

import "@/app/meta-shell.css";
import "@/app/meta-instagram.css";

const COPY = META_COPY.instagram;

type Note = { tone: "info" | "error"; text: string };

/** Plain words for an API error code of the Instagram routes (or the generic text). */
export function instagramErrorText(caught: unknown, fallback: string): string {
  if (caught instanceof MetaError && COPY.errors[caught.code])
    return COPY.errors[caught.code];
  const failure = metaFailureKind(caught);
  if (failure === "forbidden" || failure === "session")
    return META_COPY.failure[failure];
  return fallback;
}

function accountName(account: InstagramAccount): string {
  return account.username ? `@${account.username}` : account.ig_user_id;
}

const HEALTH_TONE: Record<string, StatusTone> = {
  healthy: "success",
  degraded: "warning",
  unhealthy: "danger",
};

/** Health of the connection (token refresh, revoked access): icon plus text. */
export function InstagramHealthPill({ health }: { health: string }) {
  return (
    <StatusPill
      tone={HEALTH_TONE[health] ?? "neutral"}
      data-testid="meta-ig-health"
      data-status={health}
    >
      {COPY.health[health] ?? health}
    </StatusPill>
  );
}

/** The one sentence that explains an account needing attention, or null. */
function attentionText(account: InstagramAccount): string | null {
  if (account.status === "needs_reauth") return COPY.needsReauthNote;
  if (account.status === "disconnected") return COPY.disconnectedNote;
  if (account.health_status === "degraded") return COPY.degradedNote;
  return null;
}

function needsReconnect(account: InstagramAccount): boolean {
  return account.status !== "connected" || account.health_status !== "healthy";
}

/**
 * Instagram Login (accounts with no Facebook Page) is hidden, not removed: Instagram refuses
 * it for this app ("Invalid platform app"). Set to true to offer the choice again once fixed.
 */
const OFFER_INSTAGRAM_LOGIN: boolean = false;

/** The connect button (Facebook Login for Business); leaves the page for Meta on success. */
export function InstagramConnect({
  tenantId,
  allowed,
  returnTo,
  onError,
}: {
  tenantId: string;
  allowed: boolean;
  returnTo: string;
  onError?: (text: string) => void;
}) {
  const [login, setLogin] = useState<InstagramLoginMode>("unified");
  return (
    <div className="meta-ig-connect" data-testid="meta-ig-connect">
      {allowed && OFFER_INSTAGRAM_LOGIN && (
        <Field label={COPY.loginLabel} hint={COPY.loginHint}>
          {(control) => (
            <select
              {...control}
              data-testid="meta-ig-login"
              value={login}
              onChange={(event) =>
                setLogin(event.target.value as InstagramLoginMode)
              }
            >
              <option value="unified">{COPY.login.unified}</option>
              <option value="instagram">{COPY.login.instagram}</option>
            </select>
          )}
        </Field>
      )}
      <MetaConnectButton
        platform="instagram"
        allowed={allowed}
        onConnect={async () => {
          try {
            await startInstagramConnect(tenantId, { login, returnTo });
          } catch (caught) {
            onError?.(
              instagramErrorText(
                caught,
                META_COPY.connect.failed(META_COPY.platform.instagram),
              ),
            );
            throw caught;
          }
        }}
      />
    </div>
  );
}

/**
 * The native Instagram accounts of one organization (D5c): connect (Unified Login or
 * Instagram Login), the bot switch, reconnect, disconnect and (Owner) permanent delete.
 * Every member reads; Admin connects and changes; Owner deletes; the API checks again.
 * `staff` is the platform staff view of the same list: staff cannot log in to a client's
 * Instagram, so connect and reconnect are left to the organization.
 */
export function InstagramAccountsPanel({
  tenantId,
  homeHref,
  purpose = COPY.purpose,
  heading = true,
  staff = false,
  returnTo,
}: {
  tenantId: string;
  homeHref?: string;
  purpose?: string;
  /** False when the page header already names the section. */
  heading?: boolean;
  staff?: boolean;
  /** Page to come back to after Meta's login (default: the Instagram section). */
  returnTo?: string;
}) {
  const { role } = useOrgRole(tenantId);
  const canChange = orgRoleSatisfies(role, "admin");
  const canDelete = orgRoleSatisfies(role, "owner");
  const canConnect = canChange && !staff;
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const { state, reload } = useMetaResource(
    () => listInstagramAccounts(tenantId),
    tenantId,
  );
  const back = returnTo ?? `/app/${tenantId}/instagram`;

  async function run(
    accountId: string,
    action: () => Promise<unknown>,
    done?: string,
  ) {
    setBusy(accountId);
    setNote(null);
    try {
      await action();
      if (done) setNote({ tone: "info", text: done });
      reload();
    } catch (caught) {
      setNote({
        tone: "error",
        text: instagramErrorText(caught, COPY.actionFailed),
      });
    } finally {
      setBusy(null);
    }
  }

  async function reconnect(account: InstagramAccount) {
    setBusy(account.id);
    setNote(null);
    try {
      await startInstagramConnect(tenantId, {
        login: account.login,
        accountId: account.id,
        returnTo: back,
      });
    } catch (caught) {
      setNote({
        tone: "error",
        text: instagramErrorText(caught, COPY.actionFailed),
      });
      setBusy(null);
    }
  }

  const connect = (
    <InstagramConnect
      tenantId={tenantId}
      allowed={canConnect}
      returnTo={back}
      onError={(text) => setNote({ tone: "error", text })}
    />
  );

  const headAction =
    state.kind === "ready" && state.data.length > 0 && canConnect
      ? connect
      : null;

  return (
    <section
      className="meta-shell-section"
      aria-labelledby={heading ? "meta-instagram-title" : undefined}
      aria-label={heading ? undefined : COPY.title}
      data-testid="meta-instagram-accounts"
    >
      {heading && (
        <MetaSectionHead
          platform="instagram"
          titleId="meta-instagram-title"
          title={COPY.title}
          purpose={purpose}
          action={headAction}
        />
      )}
      {note && (
        <div data-testid="meta-instagram-note">
          <Notice message={note.text} tone={note.tone} scope="item" />
        </div>
      )}
      {!heading && headAction}
      <MetaStateView
        state={state}
        onRetry={reload}
        homeHref={homeHref}
        isEmpty={(accounts) => accounts.length === 0}
        emptyMessage={META_COPY.states.emptyPlatform(
          META_COPY.platform.instagram,
        )}
        emptyAction={canConnect ? connect : undefined}
      >
        {(accounts) => (
          <ul
            className="meta-account-list"
            aria-label={META_COPY.account.listLabel(
              META_COPY.platform.instagram,
            )}
          >
            {accounts.map((account) => {
              const name = accountName(account);
              const connected = account.status === "connected";
              const attention = attentionText(account);
              return (
                <li key={account.id} className="meta-ig-item">
                  <MetaAccountCard
                    account={instagramAsAccount(account)}
                    actions={
                      <>
                        <LinkButton
                          href={`/app/${tenantId}/instagram/accounts/${account.id}`}
                          size="sm"
                          data-testid={`meta-ig-open-${account.id}`}
                        >
                          {COPY.open}
                        </LinkButton>
                        {!canChange && !canDelete && (
                          <span className="muted">{COPY.readOnly}</span>
                        )}
                        {canChange && (
                          <Switch
                            checked={account.ai_enabled}
                            disabled={busy === account.id || !connected}
                            label={COPY.aiLabel}
                            hint={COPY.aiHint}
                            data-testid={`meta-ig-ai-${account.id}`}
                            onChange={(next) =>
                              void run(account.id, () =>
                                setInstagramAi(tenantId, account.id, next),
                              )
                            }
                          />
                        )}
                        {canConnect && needsReconnect(account) && (
                          <Button
                            variant="quiet"
                            disabled={busy === account.id}
                            data-testid={`meta-ig-reconnect-${account.id}`}
                            onClick={() => void reconnect(account)}
                          >
                            {COPY.reconnect}
                          </Button>
                        )}
                        {canChange && (
                          <ConfirmAction
                            testId={`meta-ig-disconnect-${account.id}`}
                            title={COPY.disconnectTitle(name)}
                            description={COPY.disconnectBody}
                            confirmLabel={COPY.disconnect}
                            disabled={
                              account.status === "disconnected" ||
                              busy === account.id
                            }
                            onConfirm={() =>
                              void run(
                                account.id,
                                () =>
                                  disconnectInstagramAccount(
                                    tenantId,
                                    account.id,
                                  ),
                                COPY.disconnected,
                              )
                            }
                          >
                            {COPY.disconnect}
                          </ConfirmAction>
                        )}
                        {canDelete && (
                          <ConfirmAction
                            testId={`meta-ig-delete-${account.id}`}
                            title={COPY.hardDeleteTitle(name)}
                            description={COPY.hardDeleteBody}
                            confirmLabel={COPY.hardDelete}
                            disabled={busy === account.id}
                            onConfirm={() =>
                              void run(
                                account.id,
                                () =>
                                  hardDeleteInstagramAccount(
                                    tenantId,
                                    account.id,
                                  ),
                                COPY.deleted,
                              )
                            }
                          >
                            {COPY.hardDelete}
                          </ConfirmAction>
                        )}
                      </>
                    }
                  />
                  {attention && (
                    <div data-testid={`meta-ig-attention-${account.id}`}>
                      <Notice message={attention} scope="item" />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </MetaStateView>
    </section>
  );
}

interface MediaState {
  items: InstagramMedia[];
  next: string | null;
  loading: boolean;
  failure: string | null;
}

/**
 * The account's posts, one page at a time ("Load more" follows Meta's cursor). With
 * `onPick` each post gets a choose button (the automation post picker).
 */
export function InstagramMediaList({
  tenantId,
  accountId,
  onPick,
  pickLabel = META_COPY.instagramAutomation.postChoose,
}: {
  tenantId: string;
  accountId: string;
  onPick?: (media: InstagramMedia) => void;
  pickLabel?: string;
}) {
  const [media, setMedia] = useState<MediaState>({
    items: [],
    next: null,
    loading: true,
    failure: null,
  });
  const started = useRef<string | null>(null);

  async function load(after: string | null, reset: boolean) {
    setMedia((current) => ({ ...current, loading: true, failure: null }));
    try {
      const page = await listInstagramMedia(tenantId, accountId, after);
      setMedia((current) => ({
        items: reset ? page.media : [...current.items, ...page.media],
        next: page.next_cursor,
        loading: false,
        failure: null,
      }));
    } catch (caught) {
      const text =
        caught instanceof MetaError && caught.code === "RECONNECT_REQUIRED"
          ? COPY.mediaReconnect
          : instagramErrorText(caught, COPY.mediaFailed);
      setMedia((current) => ({ ...current, loading: false, failure: text }));
    }
  }

  useEffect(() => {
    const key = `${tenantId}:${accountId}`;
    if (started.current === key) return;
    started.current = key;
    const timer = setTimeout(() => void load(null, true), 0);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tenantId, accountId]);

  return (
    <div data-testid="meta-ig-media">
      {media.items.length > 0 && (
        <ul className="meta-ig-media">
          {media.items.map((item) => (
            <li key={item.media_id} data-testid={`meta-ig-media-${item.media_id}`}>
              {(item.thumbnail_url || item.media_url) && (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={item.thumbnail_url || item.media_url || ""}
                  alt=""
                  loading="lazy"
                  referrerPolicy="no-referrer"
                />
              )}
              <p dir="auto">{item.label || item.caption || item.media_id}</p>
              {item.timestamp && (
                <p className="muted">
                  {new Date(item.timestamp).toLocaleDateString()}
                </p>
              )}
              {item.permalink && (
                <a href={item.permalink} target="_blank" rel="noreferrer noopener">
                  {COPY.mediaOpen}
                </a>
              )}
              {onPick && (
                <Button
                  variant="quiet"
                  data-testid={`meta-ig-pick-${item.media_id}`}
                  onClick={() => onPick(item)}
                >
                  {pickLabel}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {media.loading && <MetaLoading label={COPY.mediaLoading} />}
      {!media.loading && media.failure && (
        <Notice
          message={media.failure}
          tone="error"
          scope="item"
        />
      )}
      {!media.loading && !media.failure && media.items.length === 0 && (
        <p className="muted" data-testid="meta-ig-media-empty">
          {COPY.mediaEmpty}
        </p>
      )}
      {!media.loading && (media.next || media.failure) && (
        <div className="action-row">
          <Button
            variant="quiet"
            data-testid="meta-ig-media-more"
            onClick={() => void load(media.next, media.items.length === 0)}
          >
            {media.failure ? META_COPY.states.retry : COPY.mediaMore}
          </Button>
        </div>
      )}
    </div>
  );
}

function formatDate(value: string | null): string {
  return value ? new Date(value).toLocaleString() : COPY.tokenNoExpiry;
}

/** One Instagram account: health, login, token expiry, bot switch, reconnect, posts. */
export function InstagramAccountDetail({
  tenantId,
  accountId,
  backHref,
  staff = false,
}: {
  tenantId: string;
  accountId: string;
  backHref: string;
  staff?: boolean;
}) {
  const { role } = useOrgRole(tenantId);
  const canChange = orgRoleSatisfies(role, "admin");
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false);
  const { state, reload } = useMetaResource(
    () => getInstagramAccount(tenantId, accountId),
    `${tenantId}:${accountId}`,
  );

  async function run(action: () => Promise<unknown>, done?: string) {
    setBusy(true);
    setNote(null);
    try {
      await action();
      if (done) setNote({ tone: "info", text: done });
      reload();
    } catch (caught) {
      setNote({
        tone: "error",
        text: instagramErrorText(caught, COPY.actionFailed),
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="meta-shell" data-testid="meta-ig-detail">
      <p>
        <Link href={backHref}>{COPY.back}</Link>
      </p>
      {note && (
        <div data-testid="meta-instagram-note">
          <Notice message={note.text} tone={note.tone} scope="item" />
        </div>
      )}
      <MetaStateView state={state} onRetry={reload} homeHref={backHref}>
        {(account) => {
          const attention = attentionText(account);
          const name = accountName(account);
          return (
            <>
              <MetaAccountCard account={instagramAsAccount(account)} />
              {attention && (
                <div data-testid="meta-ig-attention">
                  <Notice message={attention} scope="item" />
                </div>
              )}
              <Card title={META_COPY.platform.instagram}>
                <dl className="meta-ig-facts">
                  <div>
                    <dt>{COPY.healthLabel}</dt>
                    <dd>
                      <InstagramHealthPill health={account.health_status} />
                    </dd>
                  </div>
                  <div>
                    <dt>{COPY.loginLabel}</dt>
                    <dd>{COPY.login[account.login] ?? account.login}</dd>
                  </div>
                  <div>
                    <dt>{COPY.tokenExpires}</dt>
                    <dd data-testid="meta-ig-token-expiry">
                      {formatDate(account.token_expires_at)}
                    </dd>
                  </div>
                  <div>
                    <dt>{COPY.connectedSince}</dt>
                    <dd>{new Date(account.created_at).toLocaleDateString()}</dd>
                  </div>
                </dl>
                {canChange && (
                  <div className="action-row">
                    <Switch
                      checked={account.ai_enabled}
                      disabled={busy || account.status !== "connected"}
                      label={COPY.aiLabel}
                      hint={COPY.aiHint}
                      data-testid="meta-ig-detail-ai"
                      onChange={(next) =>
                        void run(() =>
                          setInstagramAi(tenantId, account.id, next),
                        )
                      }
                    />
                    {!staff && needsReconnect(account) && (
                      <Button
                        variant="quiet"
                        disabled={busy}
                        data-testid="meta-ig-detail-reconnect"
                        title={COPY.reconnectHint}
                        onClick={() =>
                          void run(() =>
                            startInstagramConnect(tenantId, {
                              login: account.login,
                              accountId: account.id,
                              returnTo: `/app/${tenantId}/instagram/accounts/${account.id}`,
                            }),
                          )
                        }
                      >
                        {COPY.reconnect}
                      </Button>
                    )}
                    <ConfirmAction
                      testId="meta-ig-detail-disconnect"
                      title={COPY.disconnectTitle(name)}
                      description={COPY.disconnectBody}
                      confirmLabel={COPY.disconnect}
                      disabled={busy || account.status === "disconnected"}
                      onConfirm={() =>
                        void run(
                          () => disconnectInstagramAccount(tenantId, account.id),
                          COPY.disconnected,
                        )
                      }
                    >
                      {COPY.disconnect}
                    </ConfirmAction>
                  </div>
                )}
              </Card>
              <Card title={COPY.media}>
                {account.status === "connected" ? (
                  <InstagramMediaList
                    tenantId={tenantId}
                    accountId={account.id}
                  />
                ) : (
                  <p className="muted">{COPY.mediaReconnect}</p>
                )}
              </Card>
            </>
          );
        }}
      </MetaStateView>
    </div>
  );
}

type CallbackState =
  | { kind: "working" }
  | { kind: "off" }
  | { kind: "failed"; text: string; returnTo: string | null }
  | { kind: "choose"; accounts: SharedAccount[]; tenantId: string; returnTo: string }
  | {
      kind: "done";
      result: InstagramConnectResult;
      returnTo: string;
    };

/**
 * The page Meta sends the browser back to (INSTAGRAM_OAUTH_REDIRECT_URI). It finds the
 * organization this tab started the connect for, posts `code` and `state` once, and says
 * what happened: accounts connected, accounts owned by another organization, or why not.
 */
type SharedAccount = { ig_user_id: string; username: string };

/** The accounts a refused login shared, when the server listed them. */
function sharedAccounts(caught: unknown): SharedAccount[] {
  if (!(caught instanceof MetaError) || caught.code !== "TOO_MANY_ACCOUNTS_SHARED")
    return [];
  const rows = caught.details?.accounts;
  return Array.isArray(rows)
    ? (rows as SharedAccount[]).filter((row) => typeof row?.ig_user_id === "string")
    : [];
}

/** One button per shared account; each starts a new login limited to that account. */
function AccountChooser({
  accounts,
  tenantId,
  returnTo,
}: {
  accounts: SharedAccount[];
  tenantId: string;
  returnTo: string;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  async function choose(igUserId: string) {
    setBusy(igUserId);
    setFailure(null);
    try {
      // Only Unified Login can share several accounts at once.
      await startInstagramConnect(tenantId, { login: "unified", igUserId, returnTo });
    } catch (caught) {
      setFailure(
        instagramErrorText(
          caught,
          META_COPY.connect.failed(META_COPY.platform.instagram),
        ),
      );
      setBusy(null);
    }
  }

  return (
    <div data-testid="meta-ig-callback-choose">
      <p>{COPY.callback.chooseHelp}</p>
      {failure && <Notice message={failure} tone="error" scope="item" />}
      <ul>
        {accounts.map((account) => (
          <li key={account.ig_user_id}>
            <Button
              onClick={() => void choose(account.ig_user_id)}
              disabled={busy !== null}
              data-testid={`meta-ig-choose-${account.ig_user_id}`}
            >
              {COPY.callback.chooseOne(
                account.username ? `@${account.username}` : account.ig_user_id,
              )}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function InstagramConnectCallback({
  code,
  state,
  error,
}: {
  code: string | null;
  state: string | null;
  /** Meta's `error` (the person cancelled or refused). */
  error: string | null;
}) {
  const flag = useMetaNative();
  const [result, setResult] = useState<CallbackState>({ kind: "working" });
  const posted = useRef(false);

  useEffect(() => {
    if (flag.loading || posted.current) return;
    // Posted once per page load (the state is single use); never cancelled once started.
    posted.current = true;
    const pending = state ? takePendingInstagramConnect(state) : null;
    async function finish(): Promise<CallbackState> {
      if (!flag.enabled) return { kind: "off" };
      if (error)
        return {
          kind: "failed",
          text: COPY.callback.cancelled,
          returnTo: pending?.returnTo ?? null,
        };
      if (!code || !state)
        return { kind: "failed", text: COPY.callback.missing, returnTo: null };
      if (!pending)
        return { kind: "failed", text: COPY.callback.unknown, returnTo: null };
      try {
        const answer = await finishInstagramConnect(
          pending.tenantId,
          code,
          state,
        );
        return { kind: "done", result: answer, returnTo: pending.returnTo };
      } catch (caught) {
        const accounts = sharedAccounts(caught);
        if (accounts.length > 0)
          return {
            kind: "choose",
            accounts,
            tenantId: pending.tenantId,
            returnTo: pending.returnTo,
          };
        return {
          kind: "failed",
          text: instagramErrorText(
            caught,
            META_COPY.connect.failed(META_COPY.platform.instagram),
          ),
          returnTo: pending.returnTo,
        };
      }
    }
    void finish().then(setResult);
  }, [flag.loading, flag.enabled, code, state, error]);

  if (result.kind === "off")
    return <MetaFailureView failure={"not_available" as MetaFailure} />;

  return (
    <section className="meta-ig-callback" data-testid="meta-ig-callback" data-state={result.kind}>
      <h1>
        {result.kind === "working"
          ? COPY.callback.title
          : result.kind === "choose"
          ? COPY.callback.choose
          : result.kind === "done"
            ? COPY.callback.done
            : COPY.callback.failed}
      </h1>
      {result.kind === "working" && <MetaLoading label={COPY.callback.working} />}
      {result.kind === "failed" && (
        <div data-testid="meta-ig-callback-error">
          <Notice message={result.text} tone="error" scope="item" />
        </div>
      )}
      {result.kind === "choose" && (
        <AccountChooser
          accounts={result.accounts}
          tenantId={result.tenantId}
          returnTo={result.returnTo}
        />
      )}
      {result.kind === "done" && (
        <>
          <div data-testid="meta-ig-callback-result">
            <Notice
              scope="item"
              message={[
                COPY.connected(result.result.connected.length),
                result.result.conflicts.length > 0
                  ? COPY.conflicts(
                      result.result.conflicts
                        .map((c) => (c.username ? `@${c.username}` : c.ig_user_id))
                        .join(", "),
                    )
                  : "",
              ]
                .filter(Boolean)
                .join(" ")}
            />
          </div>
          {result.result.connected.length > 0 && (
            <ul data-testid="meta-ig-callback-connected">
              {result.result.connected.map((account) => (
                <li key={account.id} dir="auto">
                  {accountName(account)}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {result.kind !== "working" && (
        <p className="action-row">
          {"returnTo" in result && result.returnTo ? (
            <LinkButton href={result.returnTo} variant="primary" data-testid="meta-ig-callback-back">
              {COPY.callback.back}
            </LinkButton>
          ) : (
            <LinkButton href="/app" variant="primary" data-testid="meta-ig-callback-back">
              {COPY.callback.channels}
            </LinkButton>
          )}
        </p>
      )}
    </section>
  );
}
