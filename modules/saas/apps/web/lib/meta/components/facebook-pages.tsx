"use client";

import { useState } from "react";

import { orgRoleSatisfies } from "../../org-role";
import { ConfirmAction, Notice, Switch } from "../../ui";
import { useOrgRole } from "../../use-org-role";
import { META_COPY } from "../copy";
import {
  connectFacebookPages,
  disconnectFacebookPage,
  hardDeleteFacebookPage,
  listFacebookPages,
  pageAsAccount,
  setFacebookPageAi,
} from "../facebook";
import { useMetaResource, type MetaResourceState } from "../hooks";
import type { FacebookPage, MetaAccount } from "../types";
import { MetaAccountList, MetaSectionHead } from "./account-card";
import { MetaConnectButton } from "./connect-button";

import "@/app/meta-shell.css";

type Note = { tone: "info" | "error"; text: string };

/**
 * The native Facebook Pages of one organization (D3a): connect through Facebook Login for
 * Business, the bot switch per Page, disconnect and (Owner) permanent delete. Every member
 * reads; Admin connects and changes, Owner deletes; the API enforces the same again.
 */
export function FacebookPagesPanel({
  tenantId,
  homeHref,
  purpose = META_COPY.facebook.purpose,
  heading = true,
}: {
  tenantId: string;
  homeHref?: string;
  purpose?: string;
  /** False when the page header already names the section. */
  heading?: boolean;
}) {
  const { role } = useOrgRole(tenantId);
  const canChange = orgRoleSatisfies(role, "admin");
  const canDelete = orgRoleSatisfies(role, "owner");
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const { state, reload } = useMetaResource(
    () => listFacebookPages(tenantId),
    tenantId,
  );

  const pages = new Map<string, FacebookPage>(
    state.kind === "ready" ? state.data.map((page) => [page.id, page]) : [],
  );
  const accounts: MetaResourceState<MetaAccount[]> =
    state.kind === "ready"
      ? { kind: "ready", data: state.data.map(pageAsAccount) }
      : state;

  async function connect() {
    setNote(null);
    const result = await connectFacebookPages(tenantId);
    const parts = [META_COPY.facebook.connected(result.connected.length)];
    if (result.conflicts.length > 0) {
      parts.push(
        META_COPY.facebook.conflicts(
          result.conflicts.map((c) => c.page_name || c.page_id).join(", "),
        ),
      );
    }
    setNote({ tone: "info", text: parts.join(" ") });
    reload();
  }

  async function run(
    pageId: string,
    action: () => Promise<unknown>,
    done?: string,
  ) {
    setBusy(pageId);
    setNote(null);
    try {
      await action();
      if (done) setNote({ tone: "info", text: done });
      reload();
    } catch {
      setNote({ tone: "error", text: META_COPY.facebook.actionFailed });
    } finally {
      setBusy(null);
    }
  }

  const connectButton = (
    <MetaConnectButton
      platform="facebook"
      allowed={canChange}
      onConnect={connect}
    />
  );

  const headAction =
    state.kind === "ready" && state.data.length > 0 && canChange
      ? connectButton
      : null;

  return (
    <section
      className="meta-shell-section"
      aria-labelledby={heading ? "meta-facebook-title" : undefined}
      aria-label={heading ? undefined : META_COPY.facebook.title}
      data-testid="meta-facebook-pages"
    >
      {heading && (
        <MetaSectionHead
          platform="facebook"
          titleId="meta-facebook-title"
          title={META_COPY.facebook.title}
          purpose={purpose}
          action={headAction}
        />
      )}
      {note && (
        <div data-testid="meta-facebook-note">
          <Notice message={note.text} tone={note.tone} scope="item" />
        </div>
      )}
      {!heading && headAction}
      <MetaAccountList
        state={accounts}
        platform="facebook"
        onRetry={reload}
        homeHref={homeHref}
        emptyAction={connectButton}
        renderActions={(account) => {
          const page = pages.get(account.id);
          if (!page) return null;
          if (!canChange && !canDelete)
            return <span className="muted">{META_COPY.facebook.readOnly}</span>;
          const name = page.page_name || page.page_id;
          const connected = page.status === "connected";
          return (
            <>
              {canChange && (
                <Switch
                  checked={page.ai_enabled}
                  disabled={busy === page.id || !connected}
                  label={META_COPY.facebook.aiLabel}
                  hint={META_COPY.facebook.aiHint}
                  data-testid={`meta-facebook-ai-${page.id}`}
                  onChange={(next) =>
                    void run(page.id, () =>
                      setFacebookPageAi(tenantId, page.id, next),
                    )
                  }
                />
              )}
              {canChange && (
                <ConfirmAction
                  testId={`meta-facebook-disconnect-${page.id}`}
                  title={META_COPY.facebook.disconnectTitle(name)}
                  description={META_COPY.facebook.disconnectBody}
                  confirmLabel={META_COPY.facebook.disconnect}
                  disabled={!connected || busy === page.id}
                  onConfirm={() =>
                    void run(
                      page.id,
                      () => disconnectFacebookPage(tenantId, page.id),
                      META_COPY.facebook.disconnected,
                    )
                  }
                >
                  {META_COPY.facebook.disconnect}
                </ConfirmAction>
              )}
              {canDelete && (
                <ConfirmAction
                  testId={`meta-facebook-delete-${page.id}`}
                  title={META_COPY.facebook.hardDeleteTitle(name)}
                  description={META_COPY.facebook.hardDeleteBody}
                  confirmLabel={META_COPY.facebook.hardDelete}
                  disabled={busy === page.id}
                  onConfirm={() =>
                    void run(
                      page.id,
                      () => hardDeleteFacebookPage(tenantId, page.id),
                      META_COPY.facebook.deleted,
                    )
                  }
                >
                  {META_COPY.facebook.hardDelete}
                </ConfirmAction>
              )}
            </>
          );
        }}
      />
    </section>
  );
}
