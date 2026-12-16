"use client";

import { useEffect, useState } from "react";

import { InitialAvatar } from "@/components/app/initial-avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardFooter } from "@/components/ui/card";
import * as api from "@/lib/api";
import { humanLabel } from "@/lib/labels";
import { ORG_ROLE_LABEL, orgRoleFromStored } from "@/lib/org-role";
import { LinkButton, Meter, StatusBadge } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

const USAGE_KEYS = [
  "bots",
  "seats",
  "channel_connections",
  "contacts",
  "monthly_messages",
] as const;

type Details = {
  tenant: api.Tenant | null;
  quota: api.TenantQuotaStatus | null;
};

/**
 * One organization the person belongs to: who it is, its plan and how much of it is used.
 * The name, role and way in show at once; the rest fills in, and is left out if the role
 * may not read it or the request fails.
 */
export function OrganizationCard({
  membership,
}: {
  membership: api.Membership;
}) {
  const { tenant_id: id, tenant_name: name } = membership;
  const [details, setDetails] = useState<Details | null>(null);
  const { role } = useOrgRole(id);
  const shownRole = role ?? orgRoleFromStored(membership.role);
  const canAdmin = membership.role === "admin";

  useEffect(() => {
    let cancelled = false;
    void Promise.allSettled([api.getTenant(id), api.tenantQuota(id)]).then(
      ([tenant, quota]) => {
        if (cancelled) return;
        // A partial answer is left out rather than breaking the whole page.
        setDetails({
          tenant:
            tenant.status === "fulfilled" && tenant.value?.status
              ? tenant.value
              : null,
          quota:
            quota.status === "fulfilled" &&
            quota.value?.plan &&
            quota.value.usage &&
            quota.value.limits
              ? quota.value
              : null,
        });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [id]);

  const tenant = details?.tenant;
  const quota = details?.quota;
  const created = tenant?.created_at
    ? new Date(tenant.created_at).toLocaleDateString(undefined, {
        dateStyle: "medium",
      })
    : null;

  return (
    <Card data-testid="organization-card">
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-start gap-3">
          <InitialAvatar name={name} />
          <div className="min-w-0 flex-1">
            <h2 className="m-0 text-lg leading-snug font-semibold [overflow-wrap:anywhere]">
              <bdi>{name}</bdi>
            </h2>
            <p className="m-0 text-xs text-muted-foreground">
              Your role: {shownRole ? ORG_ROLE_LABEL[shownRole] : "Member"}
              {created && ` · Created ${created}`}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {tenant && (
              <StatusBadge value={tenant.status}>
                {humanLabel(tenant.status)}
              </StatusBadge>
            )}
            {quota && (
              <Badge variant="secondary">{humanLabel(quota.plan)} plan</Badge>
            )}
          </div>
        </div>
        {!details && (
          <p role="status" className="m-0 text-muted-foreground">
            Loading details…
          </p>
        )}
        {quota && (
          <dl className="m-0 grid grid-cols-[repeat(auto-fit,minmax(11rem,1fr))] gap-x-6 gap-y-3">
            {USAGE_KEYS.filter((key) => quota.usage[key] !== undefined).map(
              (key) => (
                <div key={key} className="grid gap-1">
                  <dt className="text-muted-foreground">{humanLabel(key)}</dt>
                  <dd className="m-0">
                    <Meter
                      label={humanLabel(key)}
                      used={quota.usage[key]}
                      limit={quota.limits[key]}
                    />
                  </dd>
                </div>
              ),
            )}
          </dl>
        )}
      </CardContent>
      <CardFooter className="flex-wrap justify-end gap-2">
        {canAdmin && (
          <>
            <LinkButton
              variant="secondary"
              size="sm"
              href={`/app/${id}/channels`}
            >
              Channels
            </LinkButton>
            <LinkButton
              variant="secondary"
              size="sm"
              href={`/app/${id}/settings/members`}
            >
              Team
            </LinkButton>
          </>
        )}
        <LinkButton
          variant="primary"
          size="sm"
          href={`/app/${id}`}
          aria-label={`Open ${name}`}
        >
          Open workspace
        </LinkButton>
      </CardFooter>
    </Card>
  );
}
