"use client";

import { useState } from "react";

import { orgRoleSatisfies } from "../../org-role";
import { ConfirmAction, LinkButton, Notice, Switch } from "../../ui";
import { useOrgRole } from "../../use-org-role";
import { META_COPY } from "../copy";
import { useMetaResource, type MetaResourceState } from "../hooks";
import type { MetaAccount, WhatsappNumber } from "../types";
import {
  disconnectWhatsappNumber,
  hardDeleteWhatsappNumber,
  listWhatsappNumbers,
  setWhatsappNumberAi,
  whatsappNumberAsAccount,
  whatsappNumberName,
} from "../whatsapp";
import { MetaAccountList } from "./account-card";

import "@/app/meta-shell.css";

type Note = { tone: "info" | "error"; text: string };

const COPY = META_COPY.whatsappNumbers;

/**
 * The native WhatsApp numbers of one organization on the Channels page: health, the bot
 * switch, disconnect and (Owner) permanent delete. Every member reads; Admin changes,
 * Owner deletes; the API enforces the same again.
 */
export function WhatsappNumbersPanel({
  tenantId,
  homeHref,
}: {
  tenantId: string;
  homeHref?: string;
}) {
  const { role } = useOrgRole(tenantId);
  const canChange = orgRoleSatisfies(role, "admin");
  const canDelete = orgRoleSatisfies(role, "owner");
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const { state, reload } = useMetaResource(
    () => listWhatsappNumbers(tenantId),
    tenantId,
  );

  const numbers = new Map<string, WhatsappNumber>(
    state.kind === "ready" ? state.data.map((row) => [row.id, row]) : [],
  );
  const accounts: MetaResourceState<MetaAccount[]> =
    state.kind === "ready"
      ? { kind: "ready", data: state.data.map(whatsappNumberAsAccount) }
      : state;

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
    } catch {
      setNote({ tone: "error", text: COPY.actionFailed });
    } finally {
      setBusy(null);
    }
  }

  return (
    <section
      id="whatsapp"
      className="meta-shell-section"
      aria-labelledby="meta-whatsapp-title"
      data-testid="meta-whatsapp-numbers"
    >
      <h2 id="meta-whatsapp-title">{COPY.title}</h2>
      <p className="muted">{COPY.purpose}</p>
      {note && (
        <div data-testid="meta-whatsapp-note">
          <Notice message={note.text} tone={note.tone} scope="item" />
        </div>
      )}
      <MetaAccountList
        state={accounts}
        platform="whatsapp"
        onRetry={reload}
        homeHref={homeHref}
        renderActions={(account) => {
          const number = numbers.get(account.id);
          if (!number) return null;
          const name = whatsappNumberName(number);
          const connected = number.status === "connected";
          return (
            <>
              <span
                className="muted"
                data-testid={`meta-whatsapp-health-${number.id}`}
              >
                {COPY.health(number.health_status)}
              </span>
              {canChange && homeHref && (
                <LinkButton
                  href={`${homeHref}/whatsapp/health`}
                  variant="secondary"
                  size="sm"
                >
                  {COPY.healthLink}
                </LinkButton>
              )}
              {!canChange && !canDelete && (
                <span className="muted">{COPY.readOnly}</span>
              )}
              {canChange && (
                <Switch
                  checked={number.ai_enabled}
                  disabled={busy === number.id || !connected}
                  label={COPY.aiLabel}
                  hint={COPY.aiHint}
                  data-testid={`meta-whatsapp-ai-${number.id}`}
                  onChange={(next) =>
                    void run(number.id, () =>
                      setWhatsappNumberAi(tenantId, number.id, next),
                    )
                  }
                />
              )}
              {canChange && (
                <ConfirmAction
                  testId={`meta-whatsapp-disconnect-${number.id}`}
                  title={COPY.disconnectTitle(name)}
                  description={COPY.disconnectBody}
                  confirmLabel={COPY.disconnect}
                  disabled={!connected || busy === number.id}
                  onConfirm={() =>
                    void run(
                      number.id,
                      () => disconnectWhatsappNumber(tenantId, number.id),
                      COPY.disconnected,
                    )
                  }
                >
                  {COPY.disconnect}
                </ConfirmAction>
              )}
              {canDelete && (
                <ConfirmAction
                  testId={`meta-whatsapp-delete-${number.id}`}
                  title={COPY.hardDeleteTitle(name)}
                  description={COPY.hardDeleteBody}
                  confirmLabel={COPY.hardDelete}
                  disabled={busy === number.id}
                  onConfirm={() =>
                    void run(
                      number.id,
                      () => hardDeleteWhatsappNumber(tenantId, number.id),
                      COPY.deleted,
                    )
                  }
                >
                  {COPY.hardDelete}
                </ConfirmAction>
              )}
            </>
          );
        }}
      />
    </section>
  );
}
