"use client";

/**
 * Per organization: requests from assistants that wait for a person, with exactly what will
 * be sent, and a log of what assistants did. Approving runs with the approver's own role.
 */

import { useCallback, useEffect, useState } from "react";

import {
  decideAction,
  listActions,
  listActivity,
  type Activity,
  type PendingAction,
} from "./ai-access";
import type { Me } from "./api";
import { Button, Card, ConfirmAction, DataTable, Notice } from "./ui";

interface Org {
  id: string;
  name: string;
  actions: PendingAction[];
  activity: Activity[];
}

const words = (value: string) => value.replaceAll("_", " ");

export function AiApprovals({ me }: { me: Me }) {
  const [orgs, setOrgs] = useState<Org[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setOrgs(
        await Promise.all(
          me.memberships.map(async (membership) => {
            const [actions, activity] = await Promise.all([
              listActions(membership.tenant_id),
              listActivity(membership.tenant_id),
            ]);
            return {
              id: membership.tenant_id,
              name: membership.tenant_name,
              actions,
              activity,
            };
          }),
        ),
      );
    } catch (caught) {
      setError(
        (caught as { status?: number }).status === 404
          ? "AI assistants are not turned on."
          : "Could not load the requests.",
      );
    }
  }, [me]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    return () => clearTimeout(timer);
  }, [load]);

  async function decide(
    org: Org,
    action: PendingAction,
    decision: "approve" | "reject",
  ) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const reply = await decideAction(org.id, action.id, decision);
      if (reply.status === "failed")
        setError(`It was not carried out (${reply.result_code}).`);
      else if (decision === "reject") setMessage("Rejected. Nothing happened.");
      else if (reply.result?.status === "needs_action")
        setError("Started, but not finished: check the organization's page.");
      else if (reply.result?.link_path)
        setMessage(
          `Done. Invitation link: ${window.location.origin}${reply.result.link_path}`,
        );
      else setMessage("Done.");
    } catch (caught) {
      setError((caught as Error).message || "Could not save your answer.");
    }
    await load();
    setBusy(false);
  }

  if (orgs === null)
    return error ? (
      <Notice message={error} tone="error" scope="item" />
    ) : (
      <p>Loading…</p>
    );

  return (
    <>
      {error && <Notice message={error} tone="error" scope="item" />}
      {message && <Notice message={message} scope="item" />}
      {orgs.map((org) => {
        const waiting = org.actions.filter((row) => row.status === "pending");
        return (
          <Card
            key={org.id}
            title={org.name}
            data-testid={`ai-approvals-${org.id}`}
          >
            {waiting.length === 0 && <p>Nothing is waiting.</p>}
            {waiting.map((row) => (
              <section
                key={row.id}
                data-testid="ai-pending"
                className="ai-pending"
              >
                <h3>{words(row.tool)}</h3>
                <p>{row.description}</p>
                <p>
                  Asked by <bdi>{row.connection}</bdi> for{" "}
                  <bdi dir="ltr">{row.requested_by}</bdi>,{" "}
                  {new Date(row.created_at).toLocaleString()}
                </p>
                {row.preview && (
                  <>
                    <h4>What it applies to</h4>
                    <pre data-testid="ai-preview" dir="auto">
                      {JSON.stringify(row.preview, null, 2)}
                    </pre>
                  </>
                )}
                <h4>What was asked</h4>
                <dl>
                  {Object.entries(row.arguments)
                    .filter(([name]) => name !== "organization_id")
                    .map(([name, value]) => (
                      <div key={name}>
                        <dt>{words(name)}</dt>
                        <dd>
                          <bdi style={{ whiteSpace: "pre-wrap" }}>
                            {typeof value === "string"
                              ? value
                              : JSON.stringify(value, null, 2)}
                          </bdi>
                        </dd>
                      </div>
                    ))}
                </dl>
                <div className="ai-pending-actions">
                  <ConfirmAction
                    title={`Approve: ${words(row.tool)}?`}
                    description="It is carried out now, in your name."
                    confirmLabel="Approve"
                    onConfirm={() => void decide(org, row, "approve")}
                  >
                    Approve
                  </ConfirmAction>
                  <Button
                    variant="quiet"
                    disabled={busy}
                    onClick={() => void decide(org, row, "reject")}
                  >
                    Reject
                  </Button>
                </div>
              </section>
            ))}
            {org.activity.length > 0 && (
              <DataTable
                caption="AI activity"
                rows={org.activity.map((row, index) => ({ ...row, index }))}
                rowKey={(row) => String(row.index)}
                columns={[
                  {
                    key: "at",
                    header: "When",
                    cell: (row) => new Date(row.at).toLocaleString(),
                  },
                  {
                    key: "who",
                    header: "Who",
                    cell: (row) => (
                      <>
                        <bdi dir="ltr">{row.who}</bdi>
                        {row.connection && (
                          <>
                            {" "}
                            (<bdi>{row.connection}</bdi>)
                          </>
                        )}
                      </>
                    ),
                  },
                  {
                    key: "tool",
                    header: "What",
                    cell: (row) => words(row.tool),
                  },
                  {
                    key: "result",
                    header: "Result",
                    cell: (row) => row.result,
                  },
                ]}
              />
            )}
          </Card>
        );
      })}
    </>
  );
}
