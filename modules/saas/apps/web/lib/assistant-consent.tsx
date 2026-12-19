"use client";

/**
 * The consent screen for an assistant that signs in (ChatGPT, Claude). It shows who is
 * asking and where the answer goes, and what it may do in the chosen organizations.
 */

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ACCESS_LEVELS,
  areasFor,
  getAiAccess,
  type AccessLevel,
  type Area,
} from "./ai-access";
import { api, me } from "./api";
import { Button, Card, Notice } from "./ui";

interface Org {
  id: string;
  name: string;
  blocked: boolean;
}

interface Asking {
  client_name: string;
  redirect_host: string;
}

function messageOf(caught: unknown, fallback: string): string {
  return caught instanceof Error && caught.message ? caught.message : fallback;
}

export function AssistantConsent({
  request,
}: {
  request: Record<string, string>;
}) {
  const [asking, setAsking] = useState<Asking | null>(null);
  const [orgs, setOrgs] = useState<Org[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [signedOut, setSignedOut] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [level, setLevel] = useState<AccessLevel>("read");
  const [areas, setAreas] = useState<Area[]>([]);

  const load = useCallback(async () => {
    let memberships;
    try {
      memberships = (await me()).memberships;
    } catch (caught) {
      if ((caught as { status?: number }).status === 401) setSignedOut(true);
      else setError(messageOf(caught, "Could not load your account."));
      return;
    }
    try {
      const found = await api<Asking>("account/oauth/check", {
        method: "POST",
        body: request,
      });
      setOrgs(
        await Promise.all(
          memberships.map(async (membership) => ({
            id: membership.tenant_id,
            name: membership.tenant_name,
            blocked: (await getAiAccess(membership.tenant_id)).blocked,
          })),
        ),
      );
      setAsking(found);
    } catch (caught) {
      setError(messageOf(caught, "This connection request is not valid."));
    }
  }, [request]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    return () => clearTimeout(timer);
  }, [load]);

  async function answer(path: "approve" | "deny", extra: object = {}) {
    setBusy(true);
    setError(null);
    try {
      const reply = await api<{ redirect_to: string }>(
        `account/oauth/${path}`,
        { method: "POST", body: { ...request, ...extra } },
      );
      window.location.assign(reply.redirect_to);
    } catch (caught) {
      setError(messageOf(caught, "Could not connect the assistant."));
      setBusy(false);
    }
  }

  function allow(event: FormEvent) {
    event.preventDefault();
    if (chosen.length === 0)
      return setError("Choose at least one organization.");
    void answer("approve", {
      access_level: level,
      areas: areasFor(level)
        .map((area) => area.value)
        .filter((value) => areas.includes(value)),
      tenant_ids: chosen,
    });
  }

  if (signedOut) {
    const back = `/connect/assistant?${new URLSearchParams(request)}`;
    return (
      <Card title="Connect an AI assistant">
        <p>Sign in to Business Mind to continue.</p>
        <Link href={`/login?next=${encodeURIComponent(back)}`}>Sign in</Link>
      </Card>
    );
  }
  if (asking === null)
    return error ? (
      <Notice message={error} tone="error" scope="item" />
    ) : (
      <p>Loading…</p>
    );

  return (
    <Card title="Connect an AI assistant" data-testid="assistant-consent">
      <p>
        <strong>
          <bdi>{asking.client_name}</bdi>
        </strong>{" "}
        wants to connect to your organizations. After you answer, you return to{" "}
        <bdi dir="ltr">{asking.redirect_host}</bdi>.
      </p>
      <p>
        Continue only if you started this yourself in that assistant. What it
        reads is sent to its provider. Sending, publishing, deleting and team
        changes wait for a person to approve them, and you can disconnect it on
        the Account page.
      </p>
      {error && <Notice message={error} tone="error" scope="item" />}
      <form onSubmit={allow}>
        <label>
          Access level{" "}
          <select
            value={level}
            onChange={(event) => setLevel(event.target.value as AccessLevel)}
          >
            {ACCESS_LEVELS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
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
                checked={chosen.includes(org.id)}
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
        <Button type="submit" disabled={busy}>
          {busy ? "Connecting…" : "Allow"}
        </Button>{" "}
        <Button
          type="button"
          disabled={busy}
          onClick={() => void answer("deny")}
        >
          Cancel
        </Button>
      </form>
    </Card>
  );
}
