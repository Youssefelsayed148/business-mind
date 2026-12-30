"use client";

import { AssistantChat } from "@/lib/assistant-chat";
import { useAssistant } from "@/lib/assistant-state";
import { Button, Empty, Loading, PageHeader } from "@/lib/ui";

/**
 * Assistant over this organization's own data. It only reads; when it suggests turning an
 * automation on or off, the change happens only after the person confirms it here.
 */
export default function AssistantPage() {
  const chat = useAssistant();
  if (chat.status === "loading") return <Loading />;
  if (chat.status === "unavailable") {
    return (
      <>
        <PageHeader title="Assistant" />
        <Empty>The assistant is not available for your account.</Empty>
      </>
    );
  }
  return (
    <>
      <PageHeader title="Assistant" purpose="Your organization's assistant, on every screen." />
      <div className="assistant-page">
        {chat.messages.length > 0 && (
          <div className="assistant-page-bar">
            <Button variant="quiet" onClick={chat.reset}>
              New chat
            </Button>
          </div>
        )}
        <AssistantChat />
      </div>
    </>
  );
}
