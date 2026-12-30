"use client";

import { useParams } from "next/navigation";
import type { ReactNode } from "react";

import { AgentProvider, useAgent } from "@/lib/agent-state";
import { SectionTabs } from "@/lib/section-tabs";
import { Empty, Loading, Notice, PageHeader } from "@/lib/ui";

import "@/app/agent-screen.css";

/**
 * Customer-service agent (v2): one sidebar item, its pages are tabs. Everything waits for
 * GET /agent/{tenant}/settings; a 404 (feature off or no access) is a calm "not available".
 */
export default function AgentLayout({ children }: { children: ReactNode }) {
  const params = useParams<{ tenant: string }>();
  return (
    <AgentProvider tenantId={params.tenant}>
      <AgentFrame tenantId={params.tenant}>{children}</AgentFrame>
    </AgentProvider>
  );
}

function AgentFrame({
  tenantId,
  children,
}: {
  tenantId: string;
  children: ReactNode;
}) {
  const { load, reload } = useAgent();
  const base = `/app/${tenantId}/agent`;
  if (load.kind === "loading") return <Loading />;
  if (load.kind === "unavailable") {
    return (
      <div data-testid="agent-unavailable">
        <PageHeader title="Agent" />
        <Empty>
          The customer-service agent is not available for your account.
        </Empty>
      </div>
    );
  }
  if (load.kind === "failed") {
    return (
      <>
        <PageHeader title="Agent" />
        <Notice
          tone="error"
          message="The agent settings could not be loaded."
          onRetry={reload}
          retryLabel="Try again"
        />
      </>
    );
  }
  return (
    <div className="agent-screen">
      <SectionTabs
        label="Agent section"
        testId="agent-tabs"
        tabs={[
          { href: base, label: "Settings", exact: true },
          { href: `${base}/store`, label: "Store" },
          { href: `${base}/actions`, label: "Actions" },
          { href: `${base}/tickets`, label: "Tickets" },
          { href: `${base}/refunds`, label: "Refunds" },
        ]}
      />
      {children}
    </div>
  );
}
