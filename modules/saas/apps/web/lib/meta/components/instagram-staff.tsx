"use client";

import { useState } from "react";

import { useSession } from "../../session";
import { Card, Field, LinkButton, Notice, PageHeader } from "../../ui";
import { META_COPY } from "../copy";
import { AutomationDetailView, NativeAutomationsList } from "./automations";
import { InstagramAccountsPanel } from "./instagram";
import { NativeStaffMessages } from "./staff-views";

import "@/app/staff-many-screen.css";

/**
 * Platform staff views of the native Instagram pages (D5c), shown on `/platform/instagram/*`
 * while META_NATIVE_ENABLED is on (the Many proxy pages stay while it is off). Staff pick an
 * organization and see the same accounts and automations its members see; the API checks
 * staff access on every call.
 */
function OrganizationPicker({
  value,
  onChange,
  testId,
}: {
  value: string;
  onChange: (value: string) => void;
  testId: string;
}) {
  const { staffOrganizations, staffOrganizationsError } = useSession();
  return (
    <Card title="Organization">
      <div className="staff-many-filter-grid">
        <Field label="Organization">
          {(control) => (
            <select
              {...control}
              data-testid={testId}
              value={value}
              onChange={(event) => onChange(event.target.value)}
            >
              <option value="">Choose an organization</option>
              {(staffOrganizations ?? []).map((org) => (
                <option key={org.id} value={org.id}>
                  {org.name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      {staffOrganizationsError && (
        <Notice tone="error" message={staffOrganizationsError} scope="item" />
      )}
    </Card>
  );
}

function ChooseFirst() {
  return (
    <p className="muted" data-testid="staff-ig-choose">
      Choose an organization to see its Instagram accounts and automations.
    </p>
  );
}

/** Staff: one organization's Instagram accounts (bot switch, disconnect; no connect). */
export function NativeStaffInstagramAccounts() {
  const [tenantId, setTenantId] = useState("");
  return (
    <div className="staff-many-page" data-testid="staff-ig-native-accounts">
      <PageHeader
        title={META_COPY.instagram.title}
        purpose="Instagram accounts connected by an organization. Connecting and reconnecting is done by the organization's admins. Platform staff only."
      />
      <OrganizationPicker
        value={tenantId}
        onChange={setTenantId}
        testId="staff-ig-org"
      />
      {tenantId ? (
        <InstagramAccountsPanel
          key={tenantId}
          tenantId={tenantId}
          homeHref="/platform"
          heading={false}
          staff
        />
      ) : (
        <ChooseFirst />
      )}
    </div>
  );
}

/** Staff: one organization's comment automations, on the Instagram tab. */
export function NativeStaffInstagramAutomations() {
  const [tenantId, setTenantId] = useState("");
  return (
    <div className="staff-many-page" data-testid="staff-ig-native-automations">
      <PageHeader
        title="Instagram comment automations"
        purpose="Comment-to-message automations of an organization. Each opens on the organization's Automations page. Platform staff only."
      />
      <OrganizationPicker
        value={tenantId}
        onChange={setTenantId}
        testId="staff-ig-automations-org"
      />
      {tenantId ? (
        <NativeAutomationsList
          key={tenantId}
          tenantId={tenantId}
          canManage
          initialPlatform="instagram"
        />
      ) : (
        <ChooseFirst />
      )}
    </div>
  );
}

/**
 * Staff: one native automation. Native ids belong to one organization, so the address
 * carries it (`?org=`); without it the page points back to the list.
 */
export function NativeStaffInstagramAutomation({
  tenantId,
  automationId,
}: {
  tenantId: string | null;
  automationId: string;
}) {
  if (!tenantId)
    return (
      <div className="staff-many-page" data-testid="staff-ig-native-automation">
        <PageHeader title="Instagram comment automation" />
        <Notice
          scope="item"
          message="Open an automation from the Campaigns tab: it belongs to one organization."
        />
        <p>
          <LinkButton href="/platform/instagram/campaigns">
            Instagram campaigns
          </LinkButton>
        </p>
      </div>
    );
  return (
    <div className="staff-many-page" data-testid="staff-ig-native-automation">
      <PageHeader
        title="Instagram comment automation"
        purpose="What this automation answers, what it sends and what it did. Platform staff only."
      />
      <AutomationDetailView
        tenantId={tenantId}
        automationId={automationId}
        canManage
        canDelete
      />
    </div>
  );
}

/** Staff: native Instagram messages (failed sends first), the Messages view on Instagram. */
export function NativeStaffInstagramConversations() {
  return <NativeStaffMessages initialChannel="instagram" />;
}
