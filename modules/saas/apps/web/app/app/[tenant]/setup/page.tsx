"use client";
import { useParams } from "next/navigation";

import { SetupPage } from "@/lib/setup-guide";
import { SETUP } from "@/lib/onboarding-copy";
import { PageHeader } from "@/lib/ui";

export default function TenantSetup() {
  const { tenant } = useParams<{ tenant: string }>();
  return (
    <>
      <PageHeader title={SETUP.title} purpose={SETUP.purpose} />
      <SetupPage tenant={tenant} />
    </>
  );
}
