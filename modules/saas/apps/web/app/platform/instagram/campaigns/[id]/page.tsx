"use client";

import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { NativeOrMany, NativeStaffInstagramAutomation } from "@/lib/meta/components";


import { CampaignForm } from "@/lib/many-instagram/campaign-form";
import { staffGet } from "@/lib/many-instagram/calls";
import type { Campaign } from "@/lib/many-instagram/types";
import { PageState } from "@/lib/page-state";
import { useManyData } from "@/lib/use-many";
import { LinkButton, PageHeader } from "@/lib/ui";

import "@/app/instagram-screen.css";

/** Edit one Instagram campaign (platform staff). */
function ManyEditInstagramCampaignPage() {
  const { id } = useParams<{ id: string }>();
  const { data, status } = useManyData(
    () => staffGet<Campaign>(`/campaigns/${encodeURIComponent(id)}`),
    id,
  );
  return (
    <div className="ig-page">
      <PageHeader
        title={
          data ? <span dir="auto">{`Edit ${data.name}`}</span> : "Edit campaign"
        }
        actions={
          <LinkButton href={`/platform/instagram/campaigns/${id}/stats`}>
            Stats
          </LinkButton>
        }
      />
      <PageState status={status} homeHref="/platform/instagram/campaigns">
        {data && <CampaignForm key={data.id} campaign={data} />}
      </PageState>
    </div>
  );
}

/** The native automation of one organization (`?org=`), for staff (D5c). */
function NativeAutomation() {
  const { id } = useParams<{ id: string }>();
  const org = useSearchParams().get("org");
  return <NativeStaffInstagramAutomation tenantId={org} automationId={id} />;
}

/** Native view while META_NATIVE_ENABLED is on; the Many proxy page while it is off (D5c). */
export default function EditInstagramCampaignPage() {
  return (
    <NativeOrMany
      native={() => (
        <Suspense fallback={null}>
          <NativeAutomation />
        </Suspense>
      )}
      many={() => <ManyEditInstagramCampaignPage />}
    />
  );
}
