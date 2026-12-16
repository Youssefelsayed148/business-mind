"use client";

/** One conversation per organization, shared by the Assistant tab and the floating panel. */
import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";

export interface Proposal {
  token: string;
  action: "turn_on" | "turn_off";
  platform: string;
  name: string;
  summary: string;
}
export interface Message {
  role: "user" | "assistant";
  content: string;
  proposal?: Proposal | null;
  resolved?: "applied" | "dismissed";
}
export interface Status {
  enabled: boolean;
  data?: boolean;
  automations: boolean;
  asks_per_hour: number;
}
export type Problem = "quota" | "rate" | "busy" | "setup" | "other";

export const PROBLEM_TEXT: Record<Problem, string> = {
  quota: "Your plan's usage limit has been reached. Upgrade or wait for the next period.",
  rate: "You have asked a lot of questions this hour. Please try again later.",
  busy: "The assistant is busy right now. Try again in a moment.",
  setup: "The assistant needs a bot first. Open Setup from the menu or the Overview page to create one.",
  other: "Something went wrong. Try again.",
};

function problemOf(error: unknown): Problem {
  if (error instanceof ApiError) {
    if (error.code === "QUOTA_EXCEEDED") return "quota";
    if (error.code === "RATE_LIMITED") return "rate";
    if (error.code === "ASSISTANT_NOT_READY") return "setup";
    if (error.code === "ASSISTANT_UNAVAILABLE" || error.status === 502) return "busy";
  }
  return "other";
}

interface Chat {
  tenant: string;
  messages: Message[];
  draft: string;
  busy: boolean;
  problem: Problem | null;
}
const blank = (tenant: string): Chat => ({
  tenant,
  messages: [],
  draft: "",
  busy: false,
  problem: null,
});

function useAssistantValue(tenant: string) {
  const [loaded, setLoaded] = useState<{ tenant: string; status: Status | "unavailable" } | null>(
    null,
  );
  const [stored, setChat] = useState<Chat>(() => blank(tenant));
  const chat = stored.tenant === tenant ? stored : blank(tenant);
  const status = loaded?.tenant === tenant ? loaded.status : "loading";

  useEffect(() => {
    if (!tenant) return;
    let live = true;
    api<Status>(`assistant/${tenant}/status`)
      .then((next) => live && setLoaded({ tenant, status: next }))
      .catch(() => live && setLoaded({ tenant, status: "unavailable" }));
    return () => {
      live = false;
    };
  }, [tenant]);

  /** Changes apply only while the same organization is still open. */
  const update = useCallback(
    (change: (now: Chat) => Partial<Chat>) =>
      setChat((now) => {
        const base = now.tenant === tenant ? now : blank(tenant);
        return { ...base, ...change(base) };
      }),
    [tenant],
  );

  async function send(text: string) {
    const clean = text.trim();
    if (!clean || chat.busy) return;
    const next: Message[] = [...chat.messages, { role: "user", content: clean }];
    update(() => ({ messages: next, draft: "", problem: null, busy: true }));
    try {
      const reply = await api<{ answer: string; proposal: Proposal | null }>(
        `assistant/${tenant}/ask`,
        {
          method: "POST",
          body: { messages: next.slice(-10).map(({ role, content }) => ({ role, content })) },
        },
      );
      // A conversation cleared while waiting stays cleared.
      setChat((now) =>
        now.tenant === tenant && now.messages === next
          ? {
              ...now,
              busy: false,
              messages: [
                ...next,
                { role: "assistant", content: reply.answer, proposal: reply.proposal },
              ],
            }
          : now,
      );
    } catch (error) {
      setChat((now) =>
        now.tenant === tenant && now.messages === next
          ? { ...now, busy: false, problem: problemOf(error) }
          : now,
      );
    }
  }

  const resolve = (index: number, resolved: "applied" | "dismissed") =>
    update((now) => ({
      messages: now.messages.map((m, i) => (i === index ? { ...m, resolved } : m)),
    }));

  async function confirm(index: number) {
    const proposal = chat.messages[index]?.proposal;
    if (!proposal) return;
    update(() => ({ problem: null }));
    try {
      await api(`assistant/${tenant}/confirm`, { method: "POST", body: { token: proposal.token } });
      resolve(index, "applied");
    } catch (error) {
      const problem =
        error instanceof ApiError && error.code === "PROPOSAL_INVALID" ? "other" : problemOf(error);
      update(() => ({ problem }));
    }
  }

  return {
    status,
    ...chat,
    send,
    confirm,
    dismiss: (index: number) => resolve(index, "dismissed"),
    setDraft: (draft: string) => update(() => ({ draft })),
    reset: () => setChat(blank(tenant)),
  };
}

const AssistantContext = createContext<ReturnType<typeof useAssistantValue> | null>(null);

export function AssistantProvider({
  tenant,
  children,
}: {
  tenant: string;
  children: React.ReactNode;
}) {
  return (
    <AssistantContext.Provider value={useAssistantValue(tenant)}>
      {children}
    </AssistantContext.Provider>
  );
}

export function useAssistant() {
  const value = useContext(AssistantContext);
  if (!value) throw new Error("useAssistant needs AssistantProvider");
  return value;
}
