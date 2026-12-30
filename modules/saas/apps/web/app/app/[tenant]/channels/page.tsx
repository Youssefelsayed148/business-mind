"use client";

import { useParams } from "next/navigation";

import {
  FacebookPagesPanel,
  InstagramAccountsPanel,
  WhatsappNumbersPanel,
} from "@/lib/meta/components";
import { ScreenChecklist } from "@/lib/onboarding-checklist";
import { PageHeader } from "@/lib/ui";

/**
 * One Channels page for every platform: Business Mind serves Instagram, Facebook Pages and
 * WhatsApp numbers itself. D8: the Many proxy sections are gone; with META_NATIVE_ENABLED off
 * each panel shows its not-available state.
 */
export default function ChannelsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const home = `/app/${tenantId}`;

  return (
    <>
      <PageHeader
        title="Channels"
        purpose="Instagram accounts, Facebook Pages and WhatsApp numbers connected to this organization."
      />
      <ScreenChecklist tenant={tenantId} groups={["channels"]} />
      <div data-testid="channels-native">
        <InstagramAccountsPanel
          tenantId={tenantId}
          homeHref={home}
          returnTo={`${home}/channels`}
        />
        <FacebookPagesPanel tenantId={tenantId} homeHref={home} />
        <WhatsappNumbersPanel tenantId={tenantId} homeHref={home} />
      </div>
    </>
  );
}
