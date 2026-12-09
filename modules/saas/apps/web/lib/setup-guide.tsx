"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import * as api from "@/lib/api";
import { LOCK_TEXT, SETUP, STEP_TEXT } from "@/lib/onboarding-copy";
import { Button, Card, Loading, Notice } from "@/lib/ui";
import "@/app/onboarding-screen.css";

/** The five setup steps with locked, done and skipped states. Used by /setup and the home card. */
export function useSetup(tenant: string) {
  const [state, setState] = useState<api.SetupState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState(false); // flag off (404): render nothing
  useEffect(() => {
    let live = true;
    api
      .setupState(tenant)
      .then((s) => live && setState(s))
      .catch((caught) => {
        if (!live) return;
        if ((caught as { status?: number }).status === 404) setHidden(true);
        else setError(SETUP.loadError);
      });
    return () => {
      live = false;
    };
  }, [tenant]);
  const act = useCallback(
    async (call: () => Promise<api.SetupState>) => {
      try {
        setState(await call());
      } catch {
        setError(SETUP.loadError);
      }
    },
    [],
  );
  return { state, error, hidden, act };
}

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

/** Compact card on the organization home while setup is unfinished and not hidden. */
export function SetupCard({ tenant }: { tenant: string }) {
  const { state, hidden, act } = useSetup(tenant);
  if (hidden || !state || state.dismissed || state.completed) return null;
  return (
    <Card title={SETUP.title} data-testid="setup-card">
      <p>{SETUP.progress(state.progress.done, state.progress.total)}</p>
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
