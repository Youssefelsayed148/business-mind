"use client";

import { useParams } from "next/navigation";

import { META_COPY, useMetaNative } from "@/lib/meta";
import {
  InstagramAccountDetail,
  MetaFailureView,
  MetaLoading,
} from "@/lib/meta/components";
import { useSession } from "@/lib/session";
import { PageHeader } from "@/lib/ui";

/** One Instagram account (D5c): health, bot switch, reconnect, disconnect and its posts. */
export default function InstagramAccountPage() {
  const params = useParams<{ tenant: string; accountId: string }>();
  const tenantId = params.tenant;
  const flag = useMetaNative();
  const { me } = useSession();
  const list = `/app/${tenantId}/instagram/accounts`;
  if (flag.loading) return <MetaLoading />;
  if (!flag.enabled)
    return <MetaFailureView failure="not_available" homeHref={`/app/${tenantId}`} />;
  return (
    <>
      <PageHeader
        title={META_COPY.instagram.title}
        purpose={META_COPY.instagram.detailPurpose}
      />
      <InstagramAccountDetail
        tenantId={tenantId}
        accountId={params.accountId}
        backHref={list}
        staff={me?.is_platform_staff === true}
      />
    </>
  );
}
