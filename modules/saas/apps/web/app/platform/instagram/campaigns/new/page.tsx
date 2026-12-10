"use client";

import { NativeOrMany, NativeStaffInstagramAutomations } from "@/lib/meta/components";

import { CampaignForm } from "@/lib/many-instagram/campaign-form";
import { PageHeader } from "@/lib/ui";

import "@/app/instagram-screen.css";

/** New Instagram campaign (platform staff). */
function ManyNewInstagramCampaignPage() {
  return (
    <div className="ig-page">
      <PageHeader
        title="New campaign"
        purpose="Set up a comment-triggered message campaign. It starts as a draft."
      />
      <CampaignForm />
    </div>
  );
}

/** Native view while META_NATIVE_ENABLED is on; the Many proxy page while it is off (D5c). */
export default function NewInstagramCampaignPage() {
  return (
    <NativeOrMany
      native={() => <NativeStaffInstagramAutomations />}
      many={() => <ManyNewInstagramCampaignPage />}
    />
  );
}
