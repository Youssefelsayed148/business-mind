"use client";

import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { Empty, Loading, Notice, PageHeader } from "@/lib/ui";

import "./assistant.css";

interface Proposal {
  token: string;
  action: "turn_on" | "turn_off";
  platform: string;
  name: string;
  summary: string;
}
interface Message {
  role: "user" | "assistant";
  content: string;
  proposal?: Proposal | null;
  resolved?: "applied" | "dismissed";
}
interface Status {
  enabled: boolean;
  data?: boolean;
  automations: boolean;
  asks_per_hour: number;
}

type Problem = "quota" | "rate" | "busy" | "setup" | "other" | null;

function problemOf(error: unknown): Problem {
  if (error instanceof ApiError) {
    if (error.code === "QUOTA_EXCEEDED") return "quota";
    if (error.code === "RATE_LIMITED") return "rate";
    if (error.code === "ASSISTANT_NOT_READY") return "setup";
    if (error.code === "ASSISTANT_UNAVAILABLE" || error.status === 502) return "busy";
  }
  return "other";
}

const PROBLEM_TEXT: Record<Exclude<Problem, null>, string> = {
  quota: "Your plan's usage limit has been reached. Upgrade or wait for the next period.",
  rate: "You have asked a lot of questions this hour. Please try again later.",
  busy: "The assistant is busy right now. Try again in a moment.",
  setup: "The assistant needs a bot first. Open Setup from the menu or the Overview page to create one.",
  other: "Something went wrong. Try again.",
};

const GUIDE_EXAMPLES = [
  "Help me get set up. What should I do first?",
  "How do I connect WhatsApp, Facebook or Instagram?",
  "How do I teach the assistant about my business?",
  "What do you recommend I do this week?",
];
const DATA_EXAMPLES = [
  "How many conversations did we have this week?",
  "What are customers asking most?",
  "Which questions could the bot not answer?",
  "Which automations are on?",
];

/**
 * Assistant over this organization's own data. It only reads; when it suggests turning an
 * automation on or off, the change happens only after the person confirms it here.
 */
export default function AssistantPage() {
  const { tenant } = useParams<{ tenant: string }>();
  const [status, setStatus] = useState<Status | "loading" | "unavailable">("loading");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api<Status>(`assistant/${tenant}/status`)
      .then(setStatus)
      .catch(() => setStatus("unavailable"));
  }, [tenant]);
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [messages, busy]);

  async function send(text: string) {
    const clean = text.trim();
    if (!clean || busy) return;
    const next: Message[] = [...messages, { role: "user", content: clean }];
    setMessages(next);
    setDraft("");
    setProblem(null);
    setBusy(true);
    try {
      const reply = await api<{ answer: string; proposal: Proposal | null }>(
        `assistant/${tenant}/ask`,
        {
          method: "POST",
          body: {
            messages: next.slice(-10).map(({ role, content }) => ({ role, content })),
          },
        },
      );
      setMessages([
        ...next,
        { role: "assistant", content: reply.answer, proposal: reply.proposal },
      ]);
    } catch (error) {
      setProblem(problemOf(error));
    } finally {
      setBusy(false);
    }
  }

  async function confirm(index: number) {
    const proposal = messages[index]?.proposal;
    if (!proposal) return;
    setProblem(null);
    try {
      await api(`assistant/${tenant}/confirm`, {
        method: "POST",
        body: { token: proposal.token },
      });
      setMessages((all) =>
        all.map((m, i) => (i === index ? { ...m, resolved: "applied" } : m)),
      );
    } catch (error) {
      setProblem(
        error instanceof ApiError && error.code === "PROPOSAL_INVALID"
          ? "other"
          : problemOf(error),
      );
    }
  }

  const dismiss = (index: number) =>
    setMessages((all) =>
      all.map((m, i) => (i === index ? { ...m, resolved: "dismissed" } : m)),
    );

  if (status === "loading") return <Loading />;
  if (status === "unavailable") {
    return (
      <>
        <PageHeader title="Assistant" />
        <Empty>The assistant is not available for your account.</Empty>
      </>
    );
  }

  const examples = status.data ? [...GUIDE_EXAMPLES, ...DATA_EXAMPLES] : GUIDE_EXAMPLES;
  return (
    <>
      <PageHeader
        title="Assistant"
        purpose={
          status.data
            ? "Ask how to use the app, get set up and connected, or what to do next. It can also answer from your own conversations. It only reads; changes happen only when you confirm them."
            : "Ask how to use the app, get set up and connected, or what to do next. It only reads and never changes anything."
        }
      />
      <div className="assistant" data-testid="assistant">
        {messages.length === 0 && (
          <div className="assistant-empty" data-testid="assistant-empty">
            <p>Try one of these:</p>
            <div className="assistant-examples">
              {examples.map((example) => (
                <button
                  key={example}
                  type="button"
                  className="quiet-button"
                  onClick={() => send(example)}
                >
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        <ol className="assistant-thread" aria-live="polite">
          {messages.map((message, index) => (
            <li key={index} className="assistant-message" data-role={message.role}>
              <p>{message.content}</p>
              {message.proposal && (
                <div className="assistant-proposal" data-testid="assistant-proposal">
                  <strong>Suggested change</strong>
                  <p>{message.proposal.summary}</p>
                  {message.resolved === "applied" && (
                    <p role="status" data-testid="proposal-applied">
                      Done. The change was applied.
                    </p>
                  )}
                  {message.resolved === "dismissed" && <p>Dismissed. Nothing was changed.</p>}
                  {!message.resolved && (
                    <div className="assistant-actions">
                      <button type="button" data-testid="proposal-confirm" onClick={() => confirm(index)}>
                        Confirm
                      </button>
                      <button
                        type="button"
                        className="quiet-button"
                        data-testid="proposal-dismiss"
                        onClick={() => dismiss(index)}
                      >
                        Dismiss
                      </button>
                    </div>
                  )}
                </div>
              )}
            </li>
          ))}
          {busy && (
            <li className="assistant-message" data-role="assistant">
              <p>Thinking…</p>
            </li>
          )}
        </ol>
        {problem && <Notice tone="error" message={PROBLEM_TEXT[problem]} scope="item" />}
        <form
          className="assistant-form"
          onSubmit={(event) => {
            event.preventDefault();
            void send(draft);
          }}
        >
          <label className="sr-only" htmlFor="assistant-input">
            Your question
          </label>
          <textarea
            id="assistant-input"
            value={draft}
            maxLength={2000}
            rows={2}
            placeholder="Ask a question"
            onChange={(event) => setDraft(event.target.value)}
          />
          <button type="submit" disabled={busy || !draft.trim()}>
            Ask
          </button>
        </form>
        <div ref={end} />
      </div>
    </>
  );
}
