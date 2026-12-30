"use client";

/** /account/ai-approvals: what assistants are waiting for, and what they have done. */

import { useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { AiApprovals } from "@/lib/ai-approvals";
import { AppShell } from "@/lib/app-header";
import { useSession } from "@/lib/session";
import { PageHeader } from "@/lib/ui";
import "@/app/auth-screen.css";

export default function AiApprovalsPage() {
  const { me, loading } = useSession();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !me) router.replace("/login?next=/account/ai-approvals");
  }, [loading, me, router]);

  if (loading || !me) return null;

  return (
    <AppShell platform={me.is_platform_staff}>
      <main className="account-page">
        <PageHeader
          title="AI approvals"
          purpose="Nothing listed as waiting has happened yet."
        />
        <p>
          <Link href="/account">Back to Account</Link>
        </p>
        <AiApprovals me={me} />
      </main>
    </AppShell>
  );
}
