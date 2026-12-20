"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import {
  getAgentSettings,
  isNotAvailable,
  type AgentSettings,
} from "./agent-api";

export type AgentLoad =
  | { kind: "loading" }
  | { kind: "unavailable" }
  | { kind: "failed" }
  | { kind: "ready"; settings: AgentSettings };

interface AgentContextValue {
  tenantId: string;
  load: AgentLoad;
  reload: () => void;
  setSettings: (settings: AgentSettings) => void;
}

const AgentContext = createContext<AgentContextValue | null>(null);

/**
 * Loads GET /agent/{tenant}/settings once for the agent pages. 404 (flag off or no access)
 * is the calm "not available" state, never an error.
 */
export function AgentProvider({
  tenantId,
  children,
}: {
  tenantId: string;
  children: ReactNode;
}) {
  const [load, setLoad] = useState<AgentLoad>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    getAgentSettings(tenantId)
      .then((settings) => live && setLoad({ kind: "ready", settings }))
      .catch(
        (error) =>
          live &&
          setLoad({ kind: isNotAvailable(error) ? "unavailable" : "failed" }),
      );
    return () => {
      live = false;
    };
  }, [tenantId, attempt]);
  const reload = useCallback(() => {
    setLoad({ kind: "loading" });
    setAttempt((n) => n + 1);
  }, []);
  const setSettings = useCallback(
    (settings: AgentSettings) => setLoad({ kind: "ready", settings }),
    [],
  );
  return (
    <AgentContext.Provider value={{ tenantId, load, reload, setSettings }}>
      {children}
    </AgentContext.Provider>
  );
}

export function useAgent(): AgentContextValue {
  const value = useContext(AgentContext);
  if (!value) throw new Error("useAgent outside AgentProvider");
  return value;
}

/** Sidebar: true only once the settings endpoint answered 200 (off = 404 = no entry). */
export function useAgentAvailable(tenantId: string | undefined): boolean {
  const [answer, setAnswer] = useState<{
    tenantId: string;
    on: boolean;
  } | null>(null);
  useEffect(() => {
    if (!tenantId) return;
    let live = true;
    getAgentSettings(tenantId)
      .then(() => live && setAnswer({ tenantId, on: true }))
      .catch(() => live && setAnswer({ tenantId, on: false }));
    return () => {
      live = false;
    };
  }, [tenantId]);
  return !!tenantId && answer?.tenantId === tenantId && answer.on;
}
