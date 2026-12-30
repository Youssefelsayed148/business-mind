"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError } from "@/lib/api";
import {
  deleteAgentStore,
  getAgentStore,
  isNotAvailable,
  putAgentStore,
  testAgentStore,
  type AgentStore,
} from "@/lib/agent-api";
import { useAgent } from "@/lib/agent-state";
import { storeCodeMessage, storeIsConnected } from "@/lib/agent-ui";
import {
  Button,
  Card,
  Dialog,
  Field,
  FormSection,
  Loading,
  Notice,
  PageHeader,
  StatusBadge,
} from "@/lib/ui";

type Kind = "shopify" | "custom";

/** /agent/store: connect Shopify or a custom store. The token or key is write-only. */
export default function AgentStorePage() {
  const { tenantId } = useAgent();
  const [store, setStore] = useState<AgentStore | null>(null);
  const [state, setState] = useState<
    "loading" | "ready" | "unavailable" | "failed"
  >("loading");
  const [attempt, setAttempt] = useState(0);
  const [editing, setEditing] = useState(false);
  const [readOnly, setReadOnly] = useState(false);
  const [message, setMessage] = useState<{
    tone: "info" | "error";
    text: string;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);

  useEffect(() => {
    let live = true;
    getAgentStore(tenantId)
      .then((answer) => {
        if (!live) return;
        setStore(answer);
        setState("ready");
      })
      .catch((error) => {
        if (live) setState(isNotAvailable(error) ? "unavailable" : "failed");
      });
    return () => {
      live = false;
    };
  }, [tenantId, attempt]);

  const onWriteError = useCallback((error: unknown, fallback: string) => {
    if (isNotAvailable(error)) {
      setReadOnly(true);
      setMessage(null);
      return;
    }
    if (error instanceof ApiError && error.code === "STORE_KEYS_MISSING") {
      setMessage({
        tone: "error",
        text: storeCodeMessage("STORE_KEYS_MISSING"),
      });
      return;
    }
    if (error instanceof ApiError && error.status === 422) {
      setMessage({ tone: "error", text: error.message });
      return;
    }
    setMessage({ tone: "error", text: fallback });
  }, []);

  if (state === "loading") return <Loading />;
  if (state === "unavailable") {
    return (
      <>
        <PageHeader title="Store" />
        <div data-testid="store-unavailable">
          <Notice message="You do not have access to the store connection." />
        </div>
      </>
    );
  }
  if (state === "failed") {
    return (
      <>
        <PageHeader title="Store" />
        <Notice
          tone="error"
          message="The store connection could not be loaded."
          onRetry={() => {
            setState("loading");
            setAttempt((n) => n + 1);
          }}
          retryLabel="Try again"
        />
      </>
    );
  }

  const connected = storeIsConnected(store);

  async function runTest() {
    setBusy(true);
    setMessage(null);
    try {
      const result = await testAgentStore(tenantId);
      setMessage(
        result.ok
          ? { tone: "info", text: "The store answered. The connection works." }
          : { tone: "error", text: storeCodeMessage(result.code) },
      );
      const fresh = await getAgentStore(tenantId).catch(() => null);
      if (fresh) setStore(fresh);
    } catch (error) {
      onWriteError(error, "The test could not run. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setConfirmDisconnect(false);
    setBusy(true);
    setMessage(null);
    try {
      const answer = await deleteAgentStore(tenantId);
      setStore(answer ?? { connected: false });
      setEditing(false);
      setMessage({ tone: "info", text: "Store disconnected." });
    } catch (error) {
      onWriteError(error, "The store could not be disconnected. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Store"
        purpose="Connect your store so the agent can look up products and the customer's own orders."
      />
      {readOnly && (
        <div data-testid="store-read-only">
          <Notice message="You can view but not change the store connection. Owners and admins can change it." />
        </div>
      )}
      {message && (
        <Notice tone={message.tone} message={message.text} scope="item" />
      )}

      {connected && store && (
        <Card
          title="Connected store"
          data-testid="store-connected"
          actions={
            <StatusBadge
              value={store.status ?? "active"}
              tone={store.status === "active" ? "success" : "warning"}
            />
          }
        >
          <dl className="agent-facts">
            <div>
              <dt>Type</dt>
              <dd>{store.kind === "shopify" ? "Shopify" : "Custom store"}</dd>
            </div>
            <div>
              <dt>
                {store.kind === "shopify" ? "Shop domain" : "Store address"}
              </dt>
              <dd className="wrap-anywhere" dir="ltr">
                {store.endpoint}
              </dd>
            </div>
            {store.api_version && (
              <div>
                <dt>API version</dt>
                <dd dir="ltr">{store.api_version}</dd>
              </div>
            )}
            {store.last_error_code && (
              <div>
                <dt>Last error</dt>
                <dd data-testid="store-last-error">
                  {storeCodeMessage(store.last_error_code)}
                </dd>
              </div>
            )}
          </dl>
          <p className="field-hint">
            The token or key is stored encrypted and is never shown again.
          </p>
          {!readOnly && (
            <div className="action-row">
              <Button
                variant="quiet"
                disabled={busy}
                onClick={() => void runTest()}
                data-testid="store-test"
              >
                Test connection
              </Button>
              <Button
                variant="quiet"
                disabled={busy}
                onClick={() => setEditing(!editing)}
              >
                {editing ? "Keep current" : "Replace"}
              </Button>
              <Button
                variant="danger"
                disabled={busy}
                onClick={() => setConfirmDisconnect(true)}
                data-testid="store-disconnect"
              >
                Disconnect
              </Button>
            </div>
          )}
        </Card>
      )}

      {!readOnly && (!connected || editing) && (
        <StoreForm
          busy={busy}
          initialKind={store?.kind === "custom" ? "custom" : "shopify"}
          onSubmit={async (body) => {
            setBusy(true);
            setMessage(null);
            try {
              const answer = await putAgentStore(tenantId, body);
              setStore(answer);
              setEditing(false);
              setMessage({ tone: "info", text: "Store connected." });
              return true;
            } catch (error) {
              onWriteError(
                error,
                "The store could not be connected. Try again.",
              );
              return false;
            } finally {
              setBusy(false);
            }
          }}
        />
      )}

      <Dialog
        open={confirmDisconnect}
        onClose={() => setConfirmDisconnect(false)}
        title="Disconnect the store?"
        data-testid="store-disconnect-dialog"
      >
        <p>
          The agent stops looking up products and orders right away. The saved
          token or key is deleted; to connect again you need to type it again.
        </p>
        <div className="action-row">
          <Button
            variant="quiet"
            autoFocus
            onClick={() => setConfirmDisconnect(false)}
          >
            Cancel
          </Button>
          <Button
            variant="danger"
            onClick={() => void disconnect()}
            data-testid="store-disconnect-confirm"
          >
            Disconnect
          </Button>
        </div>
      </Dialog>
    </>
  );
}

function StoreForm({
  busy,
  initialKind,
  onSubmit,
}: {
  busy: boolean;
  initialKind: Kind;
  onSubmit: (body: {
    kind: Kind;
    endpoint: string;
    credential: string;
    api_version?: string;
  }) => Promise<boolean>;
}) {
  const [kind, setKind] = useState<Kind>(initialKind);
  const [endpoint, setEndpoint] = useState("");
  const [credential, setCredential] = useState("");
  const [apiVersion, setApiVersion] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    const target = endpoint.trim();
    if (!target) {
      setError(
        kind === "shopify"
          ? "Type the shop domain."
          : "Type the store address.",
      );
      return;
    }
    if (kind === "custom" && credential.length < 32) {
      setError("The signing key must be at least 32 characters.");
      return;
    }
    if (credential.length < 8) {
      setError("Type the Admin API access token.");
      return;
    }
    setError(null);
    const ok = await onSubmit({
      kind,
      endpoint: target,
      credential,
      ...(kind === "shopify" && apiVersion.trim()
        ? { api_version: apiVersion.trim() }
        : {}),
    });
    // The secret never stays in the page, whatever the answer.
    setCredential("");
    if (ok) setEndpoint("");
  }

  return (
    <form
      className="agent-store-form"
      data-testid="store-form"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <FormSection title="Connect a store">
        <fieldset className="agent-autonomy" disabled={busy}>
          <legend className="sr-only">Store type</legend>
          {(
            [
              [
                "shopify",
                "Shopify",
                "Your shop's myshopify.com domain and an Admin API access token.",
              ],
              [
                "custom",
                "Custom store",
                "Your store's https address and a shared signing key (see the custom store guide).",
              ],
            ] as const
          ).map(([value, label, hint]) => (
            <label
              key={value}
              className="agent-choice"
              data-checked={kind === value ? "true" : "false"}
            >
              <input
                type="radio"
                name="store-kind"
                value={value}
                checked={kind === value}
                onChange={() => {
                  setKind(value);
                  setError(null);
                }}
              />
              <span>
                <strong>{label}</strong>
                <small className="field-hint">{hint}</small>
              </span>
            </label>
          ))}
        </fieldset>
        <Field
          label={kind === "shopify" ? "Shop domain" : "Store address (https)"}
          hint={
            kind === "shopify"
              ? "For example name.myshopify.com"
              : "For example https://shop.example.com/agent"
          }
          required
        >
          {(control) => (
            <input
              {...control}
              data-testid="store-endpoint"
              dir="ltr"
              type={kind === "shopify" ? "text" : "url"}
              inputMode="url"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              maxLength={500}
              disabled={busy}
              value={endpoint}
              onChange={(event) => setEndpoint(event.target.value)}
            />
          )}
        </Field>
        <Field
          label={kind === "shopify" ? "Admin API access token" : "Signing key"}
          hint="Stored encrypted. It is never shown again, not even to you."
          required
        >
          {(control) => (
            <input
              {...control}
              data-testid="store-credential"
              dir="ltr"
              type="password"
              autoComplete="new-password"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              maxLength={4096}
              disabled={busy}
              value={credential}
              onChange={(event) => setCredential(event.target.value)}
            />
          )}
        </Field>
        {kind === "shopify" && (
          <Field
            label="API version (optional)"
            hint="Leave empty for the default."
          >
            {(control) => (
              <input
                {...control}
                data-testid="store-api-version"
                dir="ltr"
                type="text"
                maxLength={20}
                placeholder="2025-01"
                disabled={busy}
                value={apiVersion}
                onChange={(event) => setApiVersion(event.target.value)}
              />
            )}
          </Field>
        )}
        {error && <Notice tone="error" message={error} scope="item" />}
        <div className="action-row">
          <Button type="submit" disabled={busy} data-testid="store-save">
            {busy ? "Connecting..." : "Connect store"}
          </Button>
        </div>
      </FormSection>
    </form>
  );
}
