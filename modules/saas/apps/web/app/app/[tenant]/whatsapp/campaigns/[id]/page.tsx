"use client";

import { useParams } from "next/navigation";

import { WhatsappCampaignDetail } from "@/lib/meta/components";

/**
 * Served by Business Mind (D2c, lib/meta). D8: the Many-backed page is gone; with
 * META_NATIVE_ENABLED off the native view shows its not-available state.
 */
export default function WhatsappCampaignPage() {
  const params = useParams<{ tenant: string; id: string }>();
  return <WhatsappCampaignDetail tenantId={params.tenant} campaignId={params.id} />;
}
