"use client";

import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { NativeStaffInstagramAutomation } from "@/lib/meta/components";

/** The native automation of one organization (`?org=`), for staff (D5c). */
function NativeAutomation() {
  const { id } = useParams<{ id: string }>();
  const org = useSearchParams().get("org");
  return <NativeStaffInstagramAutomation tenantId={org} automationId={id} />;
}

/**
 * D8: the Many proxy page is gone; with META_NATIVE_ENABLED off the native view shows its
 * not-available state.
 */
export default function InstagramCampaignStatsPage() {
  return (
    <Suspense fallback={null}>
      <NativeAutomation />
    </Suspense>
  );
}
