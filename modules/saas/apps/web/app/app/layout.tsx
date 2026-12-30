"use client";

import { redirect, usePathname } from "next/navigation";

import { AppShell } from "@/lib/app-header";
import { AssistantLauncher } from "@/lib/assistant-launcher";
import { AssistantProvider } from "@/lib/assistant-state";
import { useCapabilities } from "@/lib/capabilities";
import { useSession } from "@/lib/session";

export default function TenantAppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const { me, loading, error } = useSession();
  const { caps, loading: capsLoading } = useCapabilities(
    typeof pathname === "string" ? pathname.split("/")[2] : undefined,
  );
  // /app/[tenant]/...
  const tenant =
    typeof pathname === "string" ? pathname.split("/")[2] : undefined;
  // Gate before mounting the shell or child pages, including direct URL visits.
  const segments = pathname.split("/").filter(Boolean);
  const operatorPage =
    segments[2] === "bots" &&
    (segments.length === 3 ||
      ["settings", "knowledge", "playground", "install"].includes(segments[4]));
  if (loading || (me && !me.is_platform_staff && capsLoading)) return null;
  if (!me && !error) redirect("/login");
  // W2: with client-owned bots on, each page opens for the roles that may use it.
  const section = segments[4];
  const allowed =
    caps.client_owned &&
    (section === undefined || section === "knowledge"
      ? true
      : section === "playground"
        ? caps.use_playground
        : caps.manage_bots);
  if (me && !me.is_platform_staff && operatorPage && !allowed)
    redirect(`/app/${tenant}`);
  return (
    <AssistantProvider tenant={tenant ?? ""}>
      <AppShell tenantId={tenant || undefined}>{children}</AppShell>
      {tenant && <AssistantLauncher />}
    </AssistantProvider>
  );
}
