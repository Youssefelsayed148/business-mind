"use client";

import Link from "next/link";

import * as api from "@/lib/api";
import { Checklist } from "@/lib/onboarding-checklist";
import { checklistItems, GROUP_TEXT, GROUPS, settled } from "@/lib/onboarding-items";
import { useSetup } from "@/lib/use-setup";
import { LOCK_TEXT, SETUP, STEP_TEXT } from "@/lib/onboarding-copy";
import { Button, Card, Loading, Notice } from "@/lib/ui";
import "@/app/onboarding-screen.css";

export function SetupSteps({
  tenant,
  state,
  act,
}: {
  tenant: string;
  state: api.SetupState;
  act: (call: () => Promise<api.SetupState>) => Promise<void>;
}) {
  return (
    <ol className="setup-steps" data-testid="setup-steps">
      {state.steps.map((step, index) => {
        const text = STEP_TEXT[step.key];
        const locked = step.lock !== null;
        return (
          <li
            key={step.key}
            className="setup-step"
            data-status={step.status}
            data-locked={locked || undefined}
            data-testid={`setup-step-${step.key}`}
          >
            <span className="setup-step-num" aria-hidden="true">
              {step.status === "done" ? "✓" : index + 1}
            </span>
            <div className="setup-step-body">
              <h3>{text.title}</h3>
              <p>{text.body}</p>
              {locked && step.lock && (
                <p className="setup-lock" data-testid={`setup-lock-${step.key}`}>
                  {LOCK_TEXT[step.lock]}
                </p>
              )}
            </div>
            <div className="setup-step-actions">
              {step.status === "done" && <span>{SETUP.done}</span>}
              {step.status === "skipped" && (
                <>
                  <span>{SETUP.skipped}</span>
                  <Button
                    variant="quiet"
                    onClick={() => act(() => api.setupUnskip(tenant, step.key))}
                  >
                    {SETUP.unskip}
                  </Button>
                </>
              )}
              {step.status === "todo" && (
                <>
                  {locked ? (
                    <Button disabled aria-disabled="true">
                      {text.cta}
                    </Button>
                  ) : (
                    <Link className="setup-cta" href={text.href(tenant)}>
                      {text.cta}
                    </Link>
                  )}
                  <Button
                    variant="quiet"
                    onClick={() => act(() => api.setupSkip(tenant, step.key))}
                  >
                    {SETUP.skip}
                  </Button>
                </>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Organization home card: progress of every screen's checklist, with a way into each. */
export function SetupCard({
  tenant,
  setup,
}: {
  tenant: string;
  setup: ReturnType<typeof useSetup>;
}) {
  const { state, hidden, act } = setup;
  if (hidden || !state?.steps || state.dismissed) return null;
  const groups = state.checks
    ? GROUPS.map((group) => ({ group, items: checklistItems(tenant, state, group) }))
    : [];
  const all = groups.flatMap(({ items }) => items);
  if (state.completed && all.every(settled)) return null;
  return (
    <Card title={SETUP.title} data-testid="setup-card">
      <p>{SETUP.progress(state.progress.done, state.progress.total)}</p>
      {groups.length > 0 && (
        <ul className="setup-groups">
          {groups.map(({ group, items }) => {
            const count = items.filter(settled).length;
            const next = items.find((item) => !settled(item) && !item.lock);
            return (
              <li key={group} data-testid={`setup-group-${group}`}>
                <Link href={next?.href ?? `/app/${tenant}/setup`}>
                  <span className="setup-group-head">
                    <strong>{GROUP_TEXT[group].short}</strong>
                    <span>
                      {count}/{items.length}
                    </span>
                  </span>
                  <span className="setup-list-bar" aria-hidden="true">
                    <i style={{ inlineSize: `${(count / items.length) * 100}%` }} />
                  </span>
                  <small>{next ? next.title : count === items.length ? SETUP.done : SETUP.waiting}</small>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      <div className="setup-card-actions">
        <Link className="setup-cta" href={`/app/${tenant}/setup`}>
          Continue setup
        </Link>
        <Button variant="quiet" onClick={() => act(() => api.setupDismiss(tenant))}>
          {SETUP.dismiss}
        </Button>
      </div>
    </Card>
  );
}

export function SetupPage({ tenant }: { tenant: string }) {
  const { state, error, hidden, act } = useSetup(tenant);
  if (hidden) return <Notice message="The setup guide is not available." />;
  if (error && !state) return <Notice message={error} tone="error" />;
  if (!state) return <Loading />;
  return (
    <div className="setup-page">
      <p>{SETUP.progress(state.progress.done, state.progress.total)}</p>
      {state.completed && <Notice message={SETUP.complete} scope="item" />}
      {error && <Notice message={error} tone="error" scope="item" />}
      <SetupSteps tenant={tenant} state={state} act={act} />
      {state.checks &&
        GROUPS.map((group) => (
          <Checklist
            key={group}
            tenant={tenant}
            group={group}
            items={checklistItems(tenant, state, group)}
            act={act}
          />
        ))}
      <div className="setup-card-actions">
        {state.dismissed ? (
          <Button variant="quiet" onClick={() => act(() => api.setupReopen(tenant))}>
            {SETUP.reopen}
          </Button>
        ) : (
          <Button variant="quiet" onClick={() => act(() => api.setupDismiss(tenant))}>
            {SETUP.dismiss}
          </Button>
        )}
      </div>
    </div>
  );
}
