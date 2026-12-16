"use client";

import { useParams } from "next/navigation";
import { ScreenChecklist } from "@/lib/onboarding-checklist";
import { useMemo, useState } from "react";

import { AccountSection } from "@/lib/many-channels/account-section";
import {
  FacebookConnect,
  WhatsappConnect,
  type ChannelNote,
} from "@/lib/many-channels/connect-buttons";
import { InstagramSection } from "@/lib/many-channels/instagram-section";
import type {
  FacebookPage,
  OrgChannelAccount,
  WhatsappAccount,
} from "@/lib/many-channels/types";
import { manyFailureKind, manyRequest, type ManyScope } from "@/lib/many";
import { useMetaNative } from "@/lib/meta";
import {
  FacebookPagesPanel,
  InstagramAccountsPanel,
  MetaLoading,
  WhatsappNumbersPanel,
} from "@/lib/meta/components";
import { orgRoleSatisfies } from "@/lib/org-role";
import { PageState } from "@/lib/page-state";
import { Notice, PageHeader } from "@/lib/ui";
import { useManyData } from "@/lib/use-many";
import { useOrgRole } from "@/lib/use-org-role";

import "@/app/channels-screen-many.css";

interface Accounts {
  whatsapp: WhatsappAccount[];
  facebook: FacebookPage[];
  /** Null while the organization-wide Meta view is not switched on in Many (it answers 404). */
  instagram: OrgChannelAccount[] | null;
}

/**
 * One Channels page for every platform. With the native engine on (META_NATIVE_ENABLED),
 * Business Mind serves Instagram, Facebook Pages and WhatsApp numbers itself and the page
 * makes no Many call. With it off, the Many proxy sections are shown as before.
 */
export default function ChannelsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const home = `/app/${tenantId}`;
  const flag = useMetaNative();

  return (
    <>
      <PageHeader
        title="Channels"
        purpose="Instagram accounts, Facebook Pages and WhatsApp numbers connected to this organization."
      />
      <ScreenChecklist tenant={tenantId} groups={["channels"]} />
      {flag.loading ? (
        <MetaLoading />
      ) : flag.enabled ? (
        <div data-testid="channels-native">
          <InstagramAccountsPanel
            tenantId={tenantId}
            homeHref={home}
            returnTo={`${home}/channels`}
          />
          <FacebookPagesPanel tenantId={tenantId} homeHref={home} />
          <WhatsappNumbersPanel tenantId={tenantId} homeHref={home} />
        </div>
      ) : (
        <ManyChannelSections tenantId={tenantId} />
      )}
    </>
  );
}

/**
 * Facebook Pages and WhatsApp numbers of one organization, through the SaaS proxy to Many
 * (native engine off). Everyone with channel access reads. Admin connects and disconnects
 * and edits AI and delegation; Owner may delete for good. Instagram shows once Many's
 * organization-wide Meta view is on; it is read from the same account list.
 */
function ManyChannelSections({ tenantId }: { tenantId: string }) {
  const scope = useMemo<ManyScope>(
    () => ({ kind: "org", tenantId }),
    [tenantId],
  );
  const { role } = useOrgRole(tenantId);
  const canConnect = orgRoleSatisfies(role, "admin");
  const canHardDelete = orgRoleSatisfies(role, "owner");
  const [note, setNote] = useState<ChannelNote | null>(null);

  const { data, status, reload } = useManyData<Accounts>(async () => {
    const [whatsapp, facebook, unified] = await Promise.all([
      manyRequest<WhatsappAccount[]>(scope, "GET", "whatsapp/accounts"),
      manyRequest<FacebookPage[]>(scope, "GET", "facebook/accounts"),
      manyRequest<OrgChannelAccount[]>(scope, "GET", "org-channels/accounts").catch(
        (caught: unknown) => {
          if (manyFailureKind(caught) === "not_available") return null;
          throw caught;
        },
      ),
    ]);
    return {
      whatsapp,
      facebook,
      instagram: unified?.filter((a) => a.platform === "instagram") ?? null,
    };
  }, tenantId);

  return (
    <>
      {note && (
        <div data-testid="channels-note">
          <Notice message={note.text} tone={note.tone} scope="item" />
        </div>
      )}
      <PageState status={status} homeHref={`/app/${tenantId}`}>
        {data && (
          <div className="mc-sections" data-testid="channels-page">
            {data.instagram && (
              <InstagramSection
                scope={scope}
                accounts={data.instagram}
                canConnect={canConnect}
                canDisconnect={canConnect}
                onChanged={reload}
                onNote={setNote}
              />
            )}
            <AccountSection
              scope={scope}
              platform="facebook"
              title="Facebook Pages"
              purpose="Comment-to-message campaigns and AI replies for connected Facebook Pages."
              noun="Page"
              accounts={data.facebook}
              emptyMessage="No Facebook Pages connected yet."
              connectButton={
                <FacebookConnect
                  scope={scope}
                  onConnected={reload}
                  onNote={setNote}
                />
              }
              canConnect={canConnect}
              canDisconnect={canConnect}
              canHardDelete={canHardDelete}
              onChanged={reload}
              onNote={setNote}
            />
            <AccountSection
              scope={scope}
              platform="whatsapp"
              title="WhatsApp numbers"
              purpose="AI replies to inbound WhatsApp messages, within Meta's 24-hour customer service window."
              noun="number"
              accounts={data.whatsapp}
              emptyMessage="No WhatsApp numbers connected yet."
              connectButton={
                <WhatsappConnect
                  scope={scope}
                  onConnected={reload}
                  onNote={setNote}
                />
              }
              canConnect={canConnect}
              canDisconnect={canConnect}
              canHardDelete={canHardDelete}
              onChanged={reload}
              onNote={setNote}
            />
          </div>
        )}
      </PageState>
    </>
  );
}
