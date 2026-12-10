"use client";

import { useParams } from "next/navigation";

import { META_COPY, useMetaNative } from "@/lib/meta";
import {
  InstagramAccountsPanel,
  MetaFailureView,
  MetaLoading,
} from "@/lib/meta/components";
import { PageHeader } from "@/lib/ui";

/**
 * The Instagram accounts of this organization (D5c), served by Business Mind: connect,
 * bot switch, reconnect and disconnect. Only while `meta_native` is on; with the flag off
 * the page is not available and makes no Instagram call (Many keeps Instagram there).
 */
export default function InstagramAccountsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const home = `/app/${tenantId}`;
  const flag = useMetaNative();
  if (flag.loading) return <MetaLoading />;
  if (!flag.enabled)
    return <MetaFailureView failure="not_available" homeHref={home} />;
  return (
    <>
      <PageHeader
        title={META_COPY.instagram.title}
        purpose={META_COPY.instagram.accountsPurpose}
      />
      <InstagramAccountsPanel
        tenantId={tenantId}
        homeHref={home}
        heading={false}
        returnTo={`${home}/instagram/accounts`}
      />
    </>
  );
}
