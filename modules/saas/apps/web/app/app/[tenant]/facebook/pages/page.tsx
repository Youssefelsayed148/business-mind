"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import type { CampaignPage } from "@/lib/many-facebook/types";
import { manyRequest } from "@/lib/many";
import { PageState } from "@/lib/page-state";
import { DataTable, Empty, PageHeader } from "@/lib/ui";
import { useManyData } from "@/lib/use-many";

/**
 * The Facebook Pages connected to this organization (read only; `facebook/accounts` is open to
 * every role). Connecting and disconnecting stay on the Channels page.
 */
export default function FacebookPagesPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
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
