"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import {
  RECORD_TITLE,
  RecordCount,
  RecordName,
  RecordTable,
} from "@/components/app/record-table";
import { manyRequest } from "@/lib/many";
import { useMetaNative } from "@/lib/meta";
import { MetaLoading, WhatsappCampaignsPanel } from "@/lib/meta/components";
import { PageState } from "@/lib/page-state";
import { useManyData } from "@/lib/use-many";
import { Button, Card, LinkButton, PageHeader, StatusBadge } from "@/lib/ui";
import {
  statusLabel,
  statusTone,
  type WhatsappCampaign,
  type WhatsappTemplate,
} from "@/lib/whatsapp-types";

import { useWhatsapp } from "../whatsapp-shell";

import "@/app/whatsapp-screen.css";

function ManyWhatsappCampaigns() {
  const { tenantId, account, outreachDisabled } = useWhatsapp();
  const base = `/app/${tenantId}/whatsapp`;
  const { data, status } = useManyData<{
    campaigns: WhatsappCampaign[];
    templates: WhatsappTemplate[];
  }>(
    async () => {
      const scope = { kind: "org", tenantId } as const;
      const [campaigns, templates] = await Promise.all([
        manyRequest<WhatsappCampaign[]>(
          scope,
          "GET",
          `whatsapp/campaigns?account_id=${account.id}`,
        ),
        manyRequest<WhatsappTemplate[]>(
          scope,
          "GET",
          `whatsapp/templates?account_id=${account.id}`,
        ),
      ]);
      return { campaigns, templates };
    },
    account.id,
    {
      isEmpty: (result) => result.campaigns.length === 0,
      emptyMessage:
        "No campaigns yet. Create a campaign to run an audience dry-run before sending.",
    },
  );
  const names = Object.fromEntries(
    (data?.templates ?? []).map((t) => [t.id, t.name]),
  );
  return (
    <>
      <PageHeader
        title="WhatsApp campaigns"
        purpose="Create compliant template campaigns and monitor their delivery lifecycle."
        actions={
          outreachDisabled ? (
            <Button disabled title="Outreach is globally disabled">
              New campaign
            </Button>
          ) : (
            <LinkButton
              href={`${base}/campaigns/new`}
              variant="primary"
              icon="plus"
              data-testid="wa-campaign-new"
            >
              New campaign
            </LinkButton>
          )
        }
      />
      <PageState status={status} homeHref={`/app/${tenantId}`}>
        {data && (
          <Card
            title="All campaigns"
            actions={
              <RecordCount count={data.campaigns.length} noun="campaign" />
            }
          >
            <div data-testid="wa-campaigns-table">
              <RecordTable
                caption="WhatsApp campaigns"
                rows={data.campaigns}
                rowKey={(row) => row.id}
                rowHref={(row) => `${base}/campaigns/${row.id}`}
                columns={[
                  {
                    key: "name",
                    header: "Campaign",
                    cell: (row) => (
                      <RecordName
                        name={row.name}
                        title={
                          <Link
                            href={`${base}/campaigns/${row.id}`}
                            dir="auto"
                            data-testid={`wa-campaign-${row.id}`}
                            data-slot="record-link"
                            className={RECORD_TITLE}
                          >
                            {row.name}
                          </Link>
                        }
                        details={
                          <span className="text-xs text-muted-foreground md:hidden">
                            {row.sent_count} of {row.total_recipients} sent
                          </span>
                        }
                      />
                    ),
                  },
                  {
                    key: "template",
                    header: "Template",
                    className: "hidden lg:table-cell",
                    cell: (row) => (
                      <span dir="auto">
                        {names[row.template_id] || "Unknown template"}
                      </span>
                    ),
                  },
                  {
                    key: "status",
                    header: "Status",
                    cell: (row) => (
                      <StatusBadge
                        value={row.status}
                        tone={statusTone(row.status)}
                      >
                        {statusLabel(row.status)}
                      </StatusBadge>
                    ),
                  },
                  {
                    key: "recipients",
                    header: "Recipients",
                    className: "hidden sm:table-cell",
                    cell: (row) => row.total_recipients,
                  },
                  {
                    key: "progress",
                    header: "Progress",
                    className: "hidden whitespace-normal md:table-cell",
                    cell: (row) =>
                      `${row.sent_count} sent · ${row.failed_count} failed · ${row.skipped_count} skipped`,
                  },
                  {
                    key: "created",
                    header: "Created",
                    className: "hidden text-muted-foreground xl:table-cell",
                    cell: (row) =>
                      new Date(row.created_at).toLocaleDateString(),
                  },
                ]}
              />
            </div>
          </Card>
        )}
      </PageState>
    </>
  );
}

/**
 * With `meta_native` on the page is served by Business Mind (D2c, lib/meta); otherwise the
 * Many-backed page above (inside the WhatsApp frame's number picker) is kept.
 */
export default function WhatsappCampaignsPage() {
  const { tenant } = useParams<{ tenant: string }>();
  const flag = useMetaNative();
  if (flag.loading) return <MetaLoading />;
  if (flag.enabled) return <WhatsappCampaignsPanel tenantId={tenant} />;
  return <ManyWhatsappCampaigns />;
}
