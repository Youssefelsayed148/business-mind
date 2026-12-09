"use client";

import { useCallback, useEffect, useState } from "react";

import { authConfig } from "../api";
import { listMetaAccounts, metaFailureKind } from "./client";
import type { MetaAccount, MetaFailure } from "./types";

/** The four states every native Meta view shows (plan section 5b). */
export type MetaResourceState<T> =
  | { kind: "loading" }
  | { kind: "ready"; data: T }
  | { kind: "failed"; failure: MetaFailure };

let metaNativeAnswer: Promise<boolean> | null = null;

/** Read `meta_native` from `GET /auth/config` once per page load; any failure means off. */
function loadMetaNative(): Promise<boolean> {
  metaNativeAnswer ??= authConfig().then(
    (config) => config.meta_native === true,
    () => false,
  );
  return metaNativeAnswer;
}

/**
 * Whether the native Meta screens are switched on (`META_NATIVE_ENABLED`).
 * `loading` is true until the answer is known; until then treat it as off.
 */
export function useMetaNative(): { enabled: boolean; loading: boolean } {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  useEffect(() => {
    let cancelled = false;
    loadMetaNative().then((value) => {
      if (!cancelled) setEnabled(value);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  return { enabled: enabled === true, loading: enabled === null };
}

/**
 * Load one Meta resource as a `MetaResourceState`. `key` re-runs the load when it
 * changes (a tenant, a filter); `reload` runs it again (the retry button).
 */
export function useMetaResource<T>(
  load: () => Promise<T>,
  key: string,
): { state: MetaResourceState<T>; reload: () => void } {
  const [state, setState] = useState<MetaResourceState<T>>({
    kind: "loading",
  });
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((value) => value + 1), []);

  useEffect(() => {
    let cancelled = false;
    // Deferred so the effect does not set state synchronously.
    const timer = setTimeout(() => {
      setState({ kind: "loading" });
      load().then(
        (data) => {
          if (!cancelled) setState({ kind: "ready", data });
        },
        (caught: unknown) => {
          if (!cancelled)
            setState({ kind: "failed", failure: metaFailureKind(caught) });
        },
      );
    }, 0);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // `load` is rebuilt every render; `key` and `tick` say when to load again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, tick]);

  return { state, reload };
}

/** Every Meta account of a tenant. Skips the call (stays loading) while `enabled` is false. */
export function useMetaAccounts(
  tenantId: string | undefined,
  enabled = true,
): { state: MetaResourceState<MetaAccount[]>; reload: () => void } {
  return useMetaResource(
    () =>
      tenantId && enabled
        ? listMetaAccounts(tenantId)
        : new Promise<MetaAccount[]>(() => undefined),
    `${tenantId ?? ""}:${enabled ? "on" : "off"}`,
  );
}
