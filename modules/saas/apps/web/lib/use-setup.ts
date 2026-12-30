"use client";

import { useCallback, useEffect, useState } from "react";

import * as api from "@/lib/api";
import { SETUP } from "@/lib/onboarding-copy";

export type SetupAct = (call: () => Promise<api.SetupState>) => Promise<void>;

const REFRESH_MS = 20_000;

/** The setup state of one organization, re-read while something is still open. */
export function useSetup(tenant: string) {
  const [state, setState] = useState<api.SetupState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hidden, setHidden] = useState(false); // flag off or not an admin (404)

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = () => {
      clearTimeout(timer);
      api
        .setupState(tenant)
        .then((next) => {
          if (!live) return;
          setState(next);
          const openItems =
            !!next?.checks && !next.dismissed && !Object.values(next.checks).every(Boolean);
          if (openItems) timer = setTimeout(load, REFRESH_MS);
        })
        .catch((caught) => {
          if (!live) return;
          if ((caught as { status?: number }).status === 404) setHidden(true);
          else setError(SETUP.loadError);
        });
    };
    load();
    window.addEventListener("focus", load);
    return () => {
      live = false;
      clearTimeout(timer);
      window.removeEventListener("focus", load);
    };
  }, [tenant]);

  const act: SetupAct = useCallback(async (call) => {
    try {
      setState(await call());
    } catch {
      setError(SETUP.loadError);
    }
  }, []);
  return { state, error, hidden, act };
}
