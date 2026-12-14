"use client";

import { useParams } from "next/navigation";

import { META_COPY } from "@/lib/meta";
import { FacebookPagesPanel } from "@/lib/meta/components";
import { PageHeader } from "@/lib/ui";

/**
 * The Facebook Pages connected to this organization, served by Business Mind (D3a: connect,
 * bot switch, disconnect here). D8: the read-only Many list is gone; with META_NATIVE_ENABLED
 * off the panel shows its not-available state.
 */
export default function FacebookPagesPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  return (
    <>
      <PageHeader
        title={META_COPY.facebook.title}
        purpose={META_COPY.facebook.pagesPurpose}
      />
      <FacebookPagesPanel
        tenantId={tenantId}
        homeHref={`/app/${tenantId}`}
        heading={false}
      />
    </>
  );
}
