"use client";

import { useParams } from "next/navigation";

import {
  MetaAccountList,
  MetaFailureView,
  MetaLoading,
} from "@/lib/meta/components";
import { META_COPY, META_PLATFORMS, useMetaAccounts, useMetaNative } from "@/lib/meta";
import { orgRoleSatisfies } from "@/lib/org-role";
import { LinkButton, PageHeader } from "@/lib/ui";
import { useOrgRole } from "@/lib/use-org-role";

/**
 * D-web shell: the tenant's Meta accounts read from the native Business Mind route
 * (`GET /tenants/{id}/meta/accounts`), one section per channel. Opens only while
 * `meta_native` is on; with the flag off it says the page is not available and makes
 * no Meta call. Not linked from the menu: the channel lanes move these components into
 * the real Channels page and remove this page.
 */
export default function NativeChannelsPage() {
  const params = useParams<{ tenant: string }>();
  const tenantId = params.tenant;
  const home = `/app/${tenantId}`;
  const flag = useMetaNative();
  const { role } = useOrgRole(tenantId);
  const { state, reload } = useMetaAccounts(tenantId, flag.enabled);

  if (flag.loading) return <MetaLoading />;
  if (!flag.enabled)
    return <MetaFailureView failure="not_available" homeHref={home} />;

  const emptyAction = orgRoleSatisfies(role, "admin") ? (
    <LinkButton href={`${home}/channels`} variant="primary">
      {META_COPY.shell.openChannels}
    </LinkButton>
  ) : undefined;

  return (
    <div className="meta-shell" data-testid="meta-shell">
      <PageHeader
        title={META_COPY.shell.title}
        purpose={META_COPY.shell.description}
      />
      {state.kind === "loading" ? (
        <MetaLoading />
      ) : state.kind === "failed" ? (
        // One failure for the page, not three repeated per section.
        <MetaFailureView
          failure={state.failure}
          onRetry={reload}
          homeHref={home}
        />
      ) : (
        META_PLATFORMS.map((platform) => (
          <section
            key={platform}
            className="meta-shell-section"
            aria-labelledby={`meta-section-${platform}`}
            data-testid={`meta-section-${platform}`}
          >
            <h2 id={`meta-section-${platform}`}>
              {META_COPY.platform[platform]}
            </h2>
            <MetaAccountList
              state={state}
              platform={platform}
              onRetry={reload}
              homeHref={home}
              emptyAction={emptyAction}
            />
          </section>
        ))
      )}
    </div>
  );
}
