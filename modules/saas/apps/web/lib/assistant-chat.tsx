"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, type ReactNode } from "react";

import { PROBLEM_TEXT, useAssistant } from "@/lib/assistant-state";
import { Icon } from "@/lib/icons";
import { checklistItems, GROUPS, settled } from "@/lib/onboarding-items";
import { useSetup } from "@/lib/use-setup";
import { Notice } from "@/lib/ui";
import "@/app/assistant-chat.css";

const GUIDE = {
  start: "Help me get set up. What should I do first?",
  channels: "How do I connect WhatsApp, Facebook or Instagram?",
  teach: "How do I teach the assistant about my business?",
  week: "What do you recommend I do this week?",
  reconnect: "Why would a channel need reconnecting?",
  automation: "How do I create a comment automation?",
  takeover: "How do I take over a conversation from the bot?",
  website: "How do I put the chat on my website?",
};
const DATA = {
  count: "How many conversations did we have this week?",
  asked: "What are customers asking most?",
  unanswered: "Which questions could the bot not answer?",
  on: "Which automations are on?",
};

/** Suggestions that fit the screen the person is on. Data questions only when allowed. */
function suggestions(section: string | undefined, data: boolean): string[] {
  const by: Record<string, [string[], string[]]> = {
    channels: [[GUIDE.channels, GUIDE.reconnect], []],
    whatsapp: [[GUIDE.channels, GUIDE.reconnect], []],
    facebook: [[GUIDE.channels, GUIDE.automation], []],
    instagram: [[GUIDE.channels, GUIDE.automation], []],
    automations: [[GUIDE.automation], [DATA.on]],
    inbox: [[GUIDE.takeover], [DATA.unanswered, DATA.asked]],
    conversations: [[GUIDE.takeover], [DATA.unanswered, DATA.asked]],
    bots: [[GUIDE.teach, GUIDE.website], [DATA.unanswered]],
    analytics: [[GUIDE.week], [DATA.count, DATA.asked]],
  };
  const [guide, numbers] = by[section ?? ""] ?? [
    [GUIDE.start, GUIDE.channels, GUIDE.teach, GUIDE.week],
    Object.values(DATA),
  ];
  return data ? [...guide, ...numbers] : guide;
}

const PAGES: [RegExp, string, string][] = [
  [/\bChannels\b/, "channels", "Channels"],
  [/\bAutomations\b/, "automations", "Automations"],
  [/\bBots\b/, "bots", "Bots"],
  [/\b(Inbox|inbox)\b/, "inbox", "Inbox"],
  [/\bContacts\b/, "contacts", "Contacts"],
  [/\bInsights\b/, "analytics", "Insights"],
];

const bold = (text: string): ReactNode[] =>
  text
    .split(/(\*\*[^*]+\*\*)/g)
    .map((part, i) =>
      part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
        <strong key={i}>{part.slice(2, -2)}</strong>
      ) : (
        part
      ),
    );

/** Paragraphs, lists and bold only, built as React nodes (never as HTML). */
function Answer({ text }: { text: string }) {
  const blocks: { kind: "p" | "ul" | "ol"; lines: string[] }[] = [];
  let gap = true;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) {
      gap = true;
      continue;
    }
    const bullet = /^[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\d+[.)]\s+(.*)$/.exec(line);
    const kind = bullet ? "ul" : numbered ? "ol" : "p";
    const value = (bullet ?? numbered)?.[1] ?? line.replace(/^#+\s+/, "");
    const last = blocks[blocks.length - 1];
    if (last && last.kind === kind && (kind !== "p" || !gap)) last.lines.push(value);
    else blocks.push({ kind, lines: [value] });
    gap = false;
  }
  return (
    <div className="chat-answer" dir="auto">
      {blocks.map((block, i) => {
        if (block.kind === "p") return <p key={i}>{bold(block.lines.join("\n"))}</p>;
        const List = block.kind;
        return (
          <List key={i}>
            {block.lines.map((line, j) => (
              <li key={j}>{bold(line)}</li>
            ))}
          </List>
        );
      })}
    </div>
  );
}

/** The first unfinished setup item, so the assistant opens with something to do. */
function NextStep({ tenant, onNavigate }: { tenant: string; onNavigate?: () => void }) {
  const { state } = useSetup(tenant);
  if (!state?.steps || !state.checks || state.dismissed) return null;
  const next = GROUPS.flatMap((group) => checklistItems(tenant, state, group)).find(
    (item) => !settled(item) && !item.lock,
  );
  if (!next) return null;
  return (
    <Link className="chat-next" href={next.href} onClick={onNavigate} data-testid="chat-next-step">
      <span>
        <small>Your next step</small>
        <strong>{next.title}</strong>
      </span>
      <Icon name="arrow-right" size={14} />
    </Link>
  );
}

/** Thread and composer. `section` picks suggestions; `onNavigate` closes the panel. */
export function AssistantChat({
  section,
  onNavigate,
  autoFocus,
}: {
  section?: string;
  onNavigate?: () => void;
  autoFocus?: boolean;
}) {
  const chat = useAssistant();
  const pathname = usePathname();
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const { messages, busy, draft, problem } = chat;
  const data = typeof chat.status === "object" && !!chat.status.data;

  useEffect(() => {
    if (messages.length || busy) end.current?.scrollIntoView?.({ block: "nearest" });
  }, [messages, busy, problem]);
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);
  useEffect(() => {
    const box = input.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 140)}px`;
  }, [draft]);

  return (
    <div className="chat" data-testid="assistant">
      <div className="chat-scroll">
        {messages.length === 0 && (
          <div className="chat-empty" data-testid="assistant-empty">
            <span className="chat-avatar is-large" aria-hidden="true">
              <Icon name="sparkle" size={24} />
            </span>
            <h2>How can I help?</h2>
            <p>
              {data
                ? "Ask how to use the app, what to do next, or about your own conversations."
                : "Ask how to use the app, get connected, or what to do next."}
            </p>
            <NextStep tenant={chat.tenant} onNavigate={onNavigate} />
            <div className="chat-chips">
              {suggestions(section, data).map((example) => (
                <button key={example} type="button" onClick={() => chat.send(example)}>
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        <ol className="assistant-thread" aria-live="polite">
          {messages.map((message, index) => (
            <li key={index} className="chat-message" data-from={message.role}>
              {message.role === "assistant" && (
                <span className="chat-avatar" aria-hidden="true">
                  <Icon name="sparkle" size={14} />
                </span>
              )}
              <div className="chat-bubble">
                {message.role === "user" ? (
                  <p dir="auto">{message.content}</p>
                ) : (
                  <Answer text={message.content} />
                )}
                {message.role === "assistant" && (
                  <div className="chat-links">
                    {PAGES.filter(
                      ([name, path]) =>
                        name.test(message.content) && !pathname.endsWith(`/${path}`),
                    )
                      .slice(0, 3)
                      .map(([, path, label]) => (
                        <Link key={path} href={`/app/${chat.tenant}/${path}`} onClick={onNavigate}>
                          Open {label}
                        </Link>
                      ))}
                  </div>
                )}
                {message.proposal && (
                  <div className="chat-proposal" data-testid="assistant-proposal">
                    <strong>Suggested change</strong>
                    <p>{message.proposal.summary}</p>
                    {message.resolved === "applied" && (
                      <p role="status" data-testid="proposal-applied">
                        Done. The change was applied.
                      </p>
                    )}
                    {message.resolved === "dismissed" && <p>Dismissed. Nothing was changed.</p>}
                    {!message.resolved && (
                      <div className="chat-proposal-actions">
                        <button
                          type="button"
                          data-testid="proposal-confirm"
                          onClick={() => chat.confirm(index)}
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          className="quiet-button"
                          data-testid="proposal-dismiss"
                          onClick={() => chat.dismiss(index)}
                        >
                          Dismiss
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </li>
          ))}
          {busy && (
            <li className="chat-message" data-from="assistant">
              <span className="chat-avatar" aria-hidden="true">
                <Icon name="sparkle" size={14} />
              </span>
              <div className="chat-bubble chat-typing">
                <span className="sr-only">Thinking…</span>
                <i aria-hidden="true" />
                <i aria-hidden="true" />
                <i aria-hidden="true" />
              </div>
            </li>
          )}
        </ol>
        {problem && <Notice tone="error" message={PROBLEM_TEXT[problem]} scope="item" />}
        <div ref={end} />
      </div>
      <form
        className="chat-composer"
        onSubmit={(event) => {
          event.preventDefault();
          void chat.send(draft);
        }}
      >
        <label className="sr-only" htmlFor="assistant-input">
          Your question
        </label>
        <textarea
          ref={input}
          id="assistant-input"
          value={draft}
          maxLength={2000}
          rows={1}
          dir="auto"
          placeholder="Ask a question"
          onChange={(event) => chat.setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            void chat.send(draft);
          }}
        />
        <button type="submit" aria-label="Ask" disabled={busy || !draft.trim()}>
          <Icon name="send" size={16} />
        </button>
      </form>
      <p className="chat-note">It only reads. Changes happen only when you confirm them.</p>
    </div>
  );
}
