"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { META_COPY, useMetaNative } from "@/lib/meta";
import { FacebookPagesPanel, MetaLoading } from "@/lib/meta/components";
import type { CampaignPage } from "@/lib/many-facebook/types";
import { manyRequest } from "@/lib/many";
import { PageState } from "@/lib/page-state";
import { DataTable, Empty, PageHeader } from "@/lib/ui";
import { useManyData } from "@/lib/use-many";

/**
 * The Facebook Pages connected to this organization. With `meta_native` on they come from
 * Business Mind (D3a: connect, bot switch, disconnect here); otherwise the read-only list
 * from Many, where connecting stays on the Channels page.
 */
export default function FacebookPagesPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const flag = useMetaNative();
  if (flag.loading) return <MetaLoading />;
  if (flag.enabled)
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
  return <ManyFacebookPages tenantId={tenantId} />;
}

/** Read-only list of the Pages Many serves (`facebook/accounts` is open to every role). */
function ManyFacebookPages({ tenantId }: { tenantId: string }) {
  const channels = `/app/${tenantId}/channels`;
  const { data, status } = useManyData<CampaignPage[]>(
    () =>
      manyRequest<CampaignPage[]>(
        { kind: "org", tenantId },
        "GET",
        "facebook/accounts",
      ),
    tenantId,
  );
  return (
    <>
      <PageHeader
        title="Facebook Pages"
        purpose="The Pages connected to this organization. Connect or disconnect a Page on the Channels page."
      />
      <PageState status={status} homeHref={`/app/${tenantId}`}>
        {data && (
          <div data-testid="fb-pages">
            <DataTable
              caption="Facebook Pages"
              rows={data}
              rowKey={(row) => String(row.id)}
              empty={
                <Empty>
                  No Facebook Pages connected yet.{" "}
                  <Link href={channels}>Go to Channels</Link>
                </Empty>
              }
              columns={[
                {
                  key: "name",
                  header: "Page",
                  cell: (row) => (
                    <span dir="auto">{row.page_name || row.page_id}</span>
                  ),
                },
                { key: "id", header: "Page ID", cell: (row) => row.page_id },
              ]}
            />
            {data.length > 0 && (
              <p>
                <Link href={channels}>Manage on Channels</Link>
              </p>
            )}
          </div>
        )}
      </PageState>
    </>
  );
}
