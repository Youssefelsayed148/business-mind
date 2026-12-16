"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { AssistantChat } from "@/lib/assistant-chat";
import { useAssistant } from "@/lib/assistant-state";
import { Icon } from "@/lib/icons";
import { useSession } from "@/lib/session";

/** The floating organization assistant on every signed-in screen except its own tab. */
export function AssistantLauncher() {
  const chat = useAssistant();
  const pathname = usePathname();
  const { me } = useSession();
  const [open, setOpen] = useState(false);
  const section = pathname.split("/")[3];
  const shown =
    typeof chat.status === "object" && chat.status.enabled === true && section !== "assistant";

  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  if (!shown) return null;
  const organization = me?.memberships.find((m) => m.tenant_id === chat.tenant)?.tenant_name;
  // Screens with a message box at the bottom keep it uncovered.
  const raised = section === "inbox" || section === "conversations";
  return (
    <div className="assistant-dock" data-raised={raised || undefined}>
      {open && (
        <div className="assistant-panel" role="dialog" aria-label="Assistant" data-testid="assistant-panel">
          <header>
            <span className="chat-avatar" aria-hidden="true">
              <Icon name="sparkle" size={16} />
            </span>
            <span className="assistant-panel-title">
              <strong>Assistant</strong>
              {organization && <small dir="auto">{organization}</small>}
            </span>
            {chat.messages.length > 0 && (
              <button type="button" onClick={chat.reset} aria-label="New chat" title="New chat">
                <Icon name="plus" size={16} />
              </button>
            )}
            <Link
              href={`/app/${chat.tenant}/assistant`}
              onClick={() => setOpen(false)}
              aria-label="Open full page"
              title="Open full page"
            >
              <Icon name="external" size={16} />
            </Link>
            <button type="button" onClick={() => setOpen(false)} aria-label="Close assistant">
              <Icon name="close" size={16} />
            </button>
          </header>
          <AssistantChat section={section} onNavigate={() => setOpen(false)} autoFocus />
        </div>
      )}
      <button
        type="button"
        className="assistant-fab"
        aria-expanded={open}
        aria-label={open ? "Hide assistant" : "Open assistant"}
        data-testid="assistant-fab"
        onClick={() => setOpen(!open)}
      >
        <Icon name={open ? "close" : "sparkle"} size={22} />
      </button>
    </div>
  );
}
