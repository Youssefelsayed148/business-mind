"use client";

import { useEffect, useState } from "react";

import { conversationTurns, type AgentTurn } from "./agent-api";
import { describeStep, humanize, toneFor } from "./agent-ui";
import { StatusBadge } from "./ui";

import "@/app/agent-screen.css";

/**
 * "Agent steps" in the conversation details (design phase 1, staff view). Hidden entirely
 * while the endpoint answers 404 (feature off or no access) and while it loads. All text is
 * plain text: no HTML, no markdown, no links.
 */
export function AgentStepsPanel({
  tenantId,
  conversationId,
}: {
  tenantId: string;
  conversationId: string;
}) {
  const [answer, setAnswer] = useState<{
    key: string;
    turns: AgentTurn[] | null;
  } | null>(null);
  const key = `${tenantId}/${conversationId}`;
  useEffect(() => {
    let live = true;
    conversationTurns(tenantId, conversationId)
      .then((result) => live && setAnswer({ key, turns: result.items }))
      .catch(() => live && setAnswer({ key, turns: null }));
    return () => {
      live = false;
    };
  }, [tenantId, conversationId, key]);
  const turns = answer?.key === key ? answer.turns : null;
  if (!turns) return null;
  // A real handover opens the panel, so the summary is the first thing staff see.
  const handedOver =
    turns[0]?.mode !== "shadow" && Boolean(turns[0]?.handover_summary);
  return (
    <details
      key={key}
      className="context-card agent-steps"
      data-testid="agent-steps"
      open={handedOver}
    >
      <summary className="context-card-title">
        Agent steps <span className="muted">({turns.length})</span>
      </summary>
      {turns.length === 0 ? (
        <p className="muted">The agent has not run in this conversation yet.</p>
      ) : (
        <ol className="agent-turns">
          {turns.map((turn) => (
            <li key={turn.id} className="agent-turn" data-testid="agent-turn">
              <div className="agent-turn-head">
                <StatusBadge value={turn.mode} tone={toneFor(turn.mode)}>
                  {humanize(turn.mode)}
                </StatusBadge>
                <StatusBadge value={turn.outcome} tone={toneFor(turn.outcome)}>
                  {humanize(turn.outcome)}
                </StatusBadge>
                <small className="muted">
                  {new Date(turn.created_at).toLocaleString()}
                </small>
              </div>
              {turn.handover_reason && (
                <p className="agent-turn-line">
                  Handover reason: {humanize(turn.handover_reason)}
                </p>
              )}
              {turn.handover_summary && (
                <p
                  dir="auto"
                  className="agent-turn-line"
                  data-testid="agent-handover-summary"
                >
                  <strong>What the customer needs:</strong>{" "}
                  {turn.handover_summary}
                </p>
              )}
              {Array.isArray(turn.steps) && turn.steps.length > 0 && (
                <ol className="agent-step-list">
                  {turn.steps.map((step, index) => (
                    <li key={index}>
                      <span>{describeStep(step)}</span>
                      {step.summary && (
                        <span dir="auto" className="agent-step-summary">
                          {String(step.summary)}
                        </span>
                      )}
                    </li>
                  ))}
                </ol>
              )}
              {turn.reply && (
                <div className="agent-draft">
                  <small className="agent-draft-label">
                    {turn.mode === "shadow" ? "Draft (not sent)" : "Reply"}
                  </small>
                  <p
                    dir="auto"
                    className="agent-summary"
                    data-testid="agent-reply"
                  >
                    {turn.reply}
                  </p>
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </details>
  );
}
