"use client";

/**
 * "AI access" on the Account page: create and revoke access tokens, and, for the
 * organizations this person owns, allow or refuse AI access. While MCP_ENABLED is
 * off the routes answer 404 and the panel renders nothing.
 */

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ACCESS_LEVELS,
  AREAS,
  areasFor,
  CREDENTIALS_CHANGED,
  createToken,
  getAiAccess,
  listTokens,
  revokeToken,
  setAiAccess,
  type AccessLevel,
  type AccessToken,
  type Area,
} from "./ai-access";
import { tenantSummary, type Me } from "./api";
import {
  Button,
  Card,
  ConfirmAction,
  DataTable,
  Field,
  Notice,
  Switch,
} from "./ui";

interface Org {
  id: string;
  name: string;
  blocked: boolean;
  blockedAreas: Area[];
  owner: boolean;
}

function messageOf(caught: unknown, fallback: string): string {
  return caught instanceof Error && caught.message ? caught.message : fallback;
}

const levelLabel = (value: AccessLevel) =>
  ACCESS_LEVELS.find((level) => level.value === value)?.label ?? value;

export function AiAccessPanel({ me }: { me: Me }) {
  const [tokens, setTokens] = useState<AccessToken[] | null>(null);
  const [orgs, setOrgs] = useState<Org[]>([]);
  const [name, setName] = useState("");
  const [level, setLevel] = useState<AccessLevel>("read");
  const [chosen, setChosen] = useState<string[]>([]);
  const [days, setDays] = useState(30);
  const [areas, setAreas] = useState<Area[]>([]);
  const [created, setCreated] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      // First: a 404 here means the feature is off, so nothing else is asked.
      const rows = await listTokens();
      const next = await Promise.all(
        me.memberships.map(async (membership) => {
          const [access, owner] = await Promise.all([
            getAiAccess(membership.tenant_id),
            tenantSummary(membership.tenant_id)
              .then((summary) => summary.role === "owner")
              .catch(() => false),
          ]);
          return {
            id: membership.tenant_id,
            name: membership.tenant_name,
            blocked: access.blocked,
            blockedAreas: access.blocked_areas ?? [],
            owner,
          };
        }),
      );
      setOrgs(next);
      setTokens(rows);
    } catch (caught) {
      if ((caught as { status?: number }).status !== 404)
        setError(messageOf(caught, "Could not load AI access."));
    }
  }, [me]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    const reload = () => {
      setCreated(null);
      void load();
    };
    window.addEventListener(CREDENTIALS_CHANGED, reload);
    return () => {
      clearTimeout(timer);
      window.removeEventListener(CREDENTIALS_CHANGED, reload);
    };
  }, [load]);

  async function create(event: FormEvent) {
    event.preventDefault();
    const tenantIds = chosen.filter((id) =>
      orgs.some((org) => org.id === id && !org.blocked),
    );
    if (!name.trim()) return setError("Give the token a name.");
    if (tenantIds.length === 0)
      return setError("Choose at least one organization.");
    setBusy(true);
    setError(null);
    try {
      const reply = await createToken({
        name: name.trim(),
        access_level: level,
        tenant_ids: tenantIds,
        areas: areasFor(level)
          .map((area) => area.value)
          .filter((value) => areas.includes(value)),
        expires_days: days,
      });
      setCreated(reply.token);
      setCopied(false);
      setName("");
      setChosen([]);
      await load();
    } catch (caught) {
      setError(messageOf(caught, "Could not create the token."));
    } finally {
      setBusy(false);
    }
  }

  async function revoke(id: string) {
    setError(null);
    try {
      await revokeToken(id);
      setCreated(null);
      await load();
    } catch (caught) {
      setError(messageOf(caught, "Could not revoke the token."));
    }
  }

  async function allow(org: Org, allowed: boolean) {
    setError(null);
    try {
      await setAiAccess(org.id, !allowed);
      await load();
    } catch (caught) {
      setError(messageOf(caught, "Could not change AI access."));
    }
  }

  async function allowArea(org: Org, area: Area, allowed: boolean) {
    setError(null);
    const next = allowed
      ? org.blockedAreas.filter((value) => value !== area)
      : [...org.blockedAreas, area];
    try {
      await setAiAccess(org.id, org.blocked, next);
      await load();
    } catch (caught) {
      setError(messageOf(caught, "Could not change AI access."));
    }
  }

  if (tokens === null)
    return error ? <Notice message={error} tone="error" scope="item" /> : null;
  const owned = orgs.filter((org) => org.owner);
  const orgName = (id: string) =>
    orgs.find((org) => org.id === id)?.name ?? "Organization you left";

  return (
    <Card title="AI access" data-testid="ai-access-panel">
      <p>
        An access token lets an AI assistant work in the organizations you
        choose. It never gets more than your own role there. Changing your
        password or signing out other devices revokes every token.
      </p>
      <p>
        <Link href="/account/ai-approvals">Approvals and AI activity</Link>
      </p>
      {error && <Notice message={error} tone="error" scope="item" />}
      {created && (
        <div data-testid="ai-token-created" className="ai-token-created">
          <Notice
            scope="item"
            message="Copy the token now. It is not shown again."
          />
          <input
            readOnly
            dir="ltr"
            aria-label="New access token"
            value={created}
            onFocus={(event) => event.target.select()}
          />
          <div className="action-row">
            <Button
              onClick={() =>
                void navigator.clipboard
                  .writeText(created)
                  .then(() => setCopied(true))
                  .catch(() =>
                    setError("Could not copy. Select the token instead."),
                  )
              }
            >
              {copied ? "Copied" : "Copy"}
            </Button>
            <Button variant="quiet" onClick={() => setCreated(null)}>
              Done
            </Button>
          </div>
        </div>
      )}

      {tokens.length > 0 && (
        <DataTable
          caption="Access tokens"
          rows={tokens}
          rowKey={(row) => row.id}
          columns={[
            {
              key: "name",
              header: "Token",
              cell: (row) => (
                <>
                  <bdi>{row.name}</bdi> <code dir="ltr">{row.prefix}…</code>
                </>
              ),
            },
            {
              key: "access",
              header: "Access",
              cell: (row) => (
                <>
                  {levelLabel(row.access_level)}
                  <br />
                  <small>{row.tenant_ids.map(orgName).join(", ")}</small>
                </>
              ),
            },
            {
              key: "expires",
              header: "Expires",
              cell: (row) => new Date(row.expires_at).toLocaleDateString(),
            },
            {
              key: "used",
              header: "Last used",
              cell: (row) =>
                row.last_used_at
                  ? new Date(row.last_used_at).toLocaleString()
                  : "Never",
            },
            {
              key: "revoke",
              header: "Actions",
              cell: (row) => (
                <ConfirmAction
                  title={`Revoke ${row.name}?`}
                  description="Anything using this token stops working at once."
                  confirmLabel="Revoke token"
                  onConfirm={() => void revoke(row.id)}
                >
                  Revoke
                </ConfirmAction>
              ),
            },
          ]}
        />
      )}

      {orgs.length === 0 ? (
        <p>You do not belong to an organization yet.</p>
      ) : (
        <form onSubmit={create} noValidate className="ai-token-form">
          <h3>New token</h3>
          <Field label="Token name" hint="For example: Claude on my laptop.">
            {(control) => (
              <input
                {...control}
                type="text"
                maxLength={100}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            )}
          </Field>
          <Field
            label="Access level"
            hint="Write only can change things but cannot read your data, apart from organization and bot names."
          >
            {(control) => (
              <select
                {...control}
                value={level}
                onChange={(event) =>
                  setLevel(event.target.value as AccessLevel)
                }
              >
                {ACCESS_LEVELS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <fieldset>
            <legend>What it may use</legend>
            {areasFor(level).map((area) => (
              <label key={area.value}>
                <input
                  type="checkbox"
                  checked={areas.includes(area.value)}
                  onChange={(event) =>
                    setAreas((current) =>
                      event.target.checked
                        ? [...current, area.value]
                        : current.filter((value) => value !== area.value),
                    )
                  }
                />{" "}
                {area.label}
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend>Organizations</legend>
            {orgs.map((org) => (
              <label key={org.id}>
                <input
                  type="checkbox"
                  disabled={org.blocked}
                  checked={!org.blocked && chosen.includes(org.id)}
                  onChange={(event) =>
                    setChosen((current) =>
                      event.target.checked
                        ? [...current, org.id]
                        : current.filter((id) => id !== org.id),
                    )
                  }
                />{" "}
                <bdi>{org.name}</bdi>
                {org.blocked && " (AI access is turned off)"}
              </label>
            ))}
          </fieldset>
          <Field label="Expires after">
            {(control) => (
              <select
                {...control}
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
              >
                <option value={7}>7 days</option>
                <option value={30}>30 days</option>
                <option value={90}>90 days</option>
              </select>
            )}
          </Field>
          <Button type="submit" disabled={busy}>
            {busy ? "Creating…" : "Create token"}
          </Button>
        </form>
      )}

      {owned.length > 0 && (
        <div data-testid="ai-access-owned">
          <h3>Organizations you own</h3>
          {owned.map((org) => (
            <div key={org.id} data-testid={`ai-switches-${org.id}`}>
              <Switch
                checked={!org.blocked}
                onChange={(allowed) => void allow(org, allowed)}
                label={<>Allow AI access to {org.name}</>}
                hint="When off, no member's token can reach this organization."
              />
              {!org.blocked &&
                AREAS.map((area) => (
                  <Switch
                    key={area.value}
                    checked={!org.blockedAreas.includes(area.value)}
                    onChange={(allowed) =>
                      void allowArea(org, area.value, allowed)
                    }
                    label={
                      <>
                        {area.label} in {org.name}
                      </>
                    }
                  />
                ))}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
