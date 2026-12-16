"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { AwayMessageCard } from "@/components/app/automations/away-message-card";

import type { CampaignPage, FacebookCampaign } from "@/lib/many-facebook/types";
import { manyRequest } from "@/lib/many";
import { useMetaNative } from "@/lib/meta";
import { MetaLoading, NativeAutomationsList } from "@/lib/meta/components";
import { orgRoleSatisfies } from "@/lib/org-role";
import { AutomationsUnified } from "@/lib/many-channels/automations-unified";
import { PageState } from "@/lib/page-state";
import { useSession } from "@/lib/session";
import { DataTable, Notice, PageHeader, StatusBadge } from "@/lib/ui";
import { useManyData } from "@/lib/use-many";
import { useOrgRole } from "@/lib/use-org-role";
import type { WhatsappAccount, WhatsappCampaign } from "@/lib/whatsapp-types";

type Channel = "WhatsApp" | "Facebook";

interface AutomationRow {
  key: string;
  channel: Channel;
  name: string;
  where: string;
  status: string;
  href: string;
}

interface Loaded {
  rows: AutomationRow[];
  problems: string[];
}

/**
 * Every automated campaign of the organization in one list, one row per campaign, with a filter
 * per channel. It only reads: each row opens the campaign on its channel's own tab, where it is
 * edited. WhatsApp needs Admin or Owner (Many checks the same on every call), so for anyone
 * else that channel is left out. Instagram campaigns and the automation log are platform-wide
 * and staff only, so staff get links to them; no client sees them.
 */
import "@/app/section-tabs.css";

function LegacyAutomations() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const { role, loading } = useOrgRole(tenantId);
  const { me } = useSession();
  const canWhatsapp = orgRoleSatisfies(role, "admin");
  const [filter, setFilter] = useState<Channel | "all">("all");

  const { data, status } = useManyData<Loaded>(
    async () => {
      const scope = { kind: "org", tenantId } as const;
      const problems: string[] = [];
      const rows: AutomationRow[] = [];
      const facebook = (async () => {
        const [campaigns, pages] = await Promise.all([
          manyRequest<FacebookCampaign[]>(scope, "GET", "facebook/campaigns"),
          manyRequest<CampaignPage[]>(scope, "GET", "facebook/accounts"),
        ]);
        return campaigns.map((campaign): AutomationRow => {
          const page = pages.find(
            (row) => String(row.id) === String(campaign.facebook_page_id),
          );
          return {
            key: `fb-${campaign.id}`,
            channel: "Facebook",
            name: campaign.name,
            where: page?.page_name || page?.page_id || "Unknown Page",
            status: campaign.status,
            href: `/app/${tenantId}/facebook/campaigns`,
          };
        });
      })();
      const whatsapp = (async () => {
        if (!canWhatsapp) return [];
        const accounts = await manyRequest<WhatsappAccount[]>(
          scope,
          "GET",
          "whatsapp/accounts",
        );
        const lists = await Promise.all(
          accounts.map(async (account) => {
            const campaigns = await manyRequest<WhatsappCampaign[]>(
              scope,
              "GET",
              `whatsapp/campaigns?account_id=${account.id}`,
            );
            return campaigns.map(
              (campaign): AutomationRow => ({
                key: `wa-${campaign.id}`,
                channel: "WhatsApp",
                name: campaign.name,
                where: account.display_phone_number || account.phone_number_id,
                status: campaign.status,
                href: `/app/${tenantId}/whatsapp/campaigns/${campaign.id}`,
              }),
            );
          }),
        );
        return lists.flat();
      })();
      const [fb, wa] = await Promise.allSettled([facebook, whatsapp]);
      if (fb.status === "fulfilled") rows.push(...fb.value);
      else problems.push("Facebook campaigns could not be loaded.");
      if (wa.status === "fulfilled") rows.push(...wa.value);
      else problems.push("WhatsApp campaigns could not be loaded.");
      if (!rows.length && problems.length === 2) {
        throw new Error("Automations could not be loaded.");
      }
      return { rows, problems };
    },
    `${tenantId}:${loading ? "wait" : canWhatsapp ? "wa" : "no-wa"}`,
    {
      isEmpty: (result) =>
        result.rows.length === 0 && result.problems.length === 0,
      emptyMessage:
        "No automations yet. Create a campaign on a channel's Campaigns tab.",
    },
  );

  const shown = (data?.rows ?? []).filter(
    (row) => filter === "all" || row.channel === filter,
  );
  const options: { value: Channel | "all"; label: string }[] = [
    { value: "all", label: "All" },
    ...(canWhatsapp ? [{ value: "WhatsApp" as const, label: "WhatsApp" }] : []),
    { value: "Facebook", label: "Facebook" },
  ];

  return (
    <>
      <PageHeader
        title="Automations"
        purpose="Every campaign that runs on its own, across your channels. Open one to edit it on its channel."
      />
      <PageState status={status} homeHref={`/app/${tenantId}`}>
        {data && (
          <div data-testid="automations-page">
            {data.problems.map((message) => (
              <Notice
                key={message}
                message={message}
                tone="error"
                scope="item"
              />
            ))}
            <p
              className="channel-filter"
              role="group"
              aria-label="Channel filter"
            >
              {options.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  className="channel-filter-chip"
                  aria-pressed={filter === option.value}
                  data-testid={`automations-filter-${option.value}`}
                  onClick={() => setFilter(option.value)}
                >
                  {option.label}
                </button>
              ))}
            </p>
            <DataTable
              caption="Automations"
              rows={shown}
              rowKey={(row) => row.key}
              columns={[
                {
                  key: "name",
                  header: "Name",
                  cell: (row) => (
                    <Link href={row.href} dir="auto">
                      {row.name}
                    </Link>
                  ),
                },
                {
                  key: "channel",
                  header: "Channel",
                  cell: (row) => row.channel,
                },
                {
                  key: "where",
                  header: "Page or number",
                  cell: (row) => <span dir="auto">{row.where}</span>,
                },
                {
                  key: "status",
                  header: "Status",
                  cell: (row) => <StatusBadge value={row.status} />,
                },
              ]}
            />
          </div>
        )}
      </PageState>
      {me?.is_platform_staff && (
        <p data-testid="automations-staff">
          Platform staff:{" "}
          <Link href="/platform/instagram/campaigns">Instagram campaigns</Link>
          {" · "}
          <Link href="/platform/logs">Automation log</Link>
        </p>
      )}
    </>
  );
}

/**
 * W4: with Many's organization-wide view on, the unified list (all three channels, counts, on/off,
 * run log); otherwise the read-only list above, exactly as before.
 */
export default function AutomationsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const { role, loading } = useOrgRole(tenantId);
  const flag = useMetaNative();
  if (loading || flag.loading) return flag.loading ? <MetaLoading /> : null;
  if (flag.enabled)
    // D4a: comment automations are native (Facebook now, Instagram with D5b).
    return (
      <>
        <PageHeader
          title="Automations"
          purpose="Replies that run on their own: after a keyword comment, or outside your working hours."
        />
        <AwayMessageCard
          tenantId={tenantId}
          canManage={orgRoleSatisfies(role, "manager")}
        />
        <NativeAutomationsList
          tenantId={tenantId}
          canManage={orgRoleSatisfies(role, "manager")}
        />
      </>
    );
  return (
    <>
      <AwayMessageCard
        tenantId={tenantId}
        canManage={orgRoleSatisfies(role, "manager")}
      />
      <AutomationsUnified
        header={
          <PageHeader
            title="Automations"
            purpose="Every campaign that runs on its own, across your channels."
          />
        }
        scope={{ kind: "org", tenantId }}
        tenantId={tenantId}
        role={role}
        fallback={<LegacyAutomations />}
      />
    </>
  );
}
