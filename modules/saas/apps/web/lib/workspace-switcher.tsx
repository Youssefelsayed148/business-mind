"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "./api";
import { Icon } from "./icons";
import { ORG_ROLE_LABEL } from "./org-role";
import { switchTarget } from "./org-switch";
import { roleSatisfies, useSession } from "./session";
import { useOrgRole } from "./use-org-role";

interface WorkspaceSwitcherProps {
  tenantId?: string;
  platform?: boolean;
  place: "sidebar" | "drawer";
  collapsed?: boolean;
  onCloseDrawer?: () => void;
}

export function WorkspaceSwitcher({
  tenantId,
  platform = false,
  place,
  collapsed = false,
  onCloseDrawer,
}: WorkspaceSwitcherProps) {
  const { me, roleIn, staffOrganizations } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [fetchedPlan, setFetchedPlan] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const role = tenantId ? roleIn(tenantId) : null;
  const canAdmin = roleSatisfies(role, "admin");
  const { role: orgRole } = useOrgRole(tenantId);
  const roleLabel = orgRole ? ORG_ROLE_LABEL[orgRole] : role;

  // Determine organizations list
  const organizations = me?.is_platform_staff
    ? (staffOrganizations ?? []).map((org) => ({
        tenant_id: org.id,
        tenant_name: org.name,
        tenant_slug: org.slug,
        plan_label: org.plan_label,
        status: org.status,
      }))
    : (me?.memberships ?? []).map((m) => ({
        tenant_id: m.tenant_id,
        tenant_name: m.tenant_name,
        tenant_slug: m.tenant_slug,
        plan_label: undefined as string | undefined,
        status: "active",
      }));

  // One organization and no staff flag: nothing to switch, so no switcher (12.3).
  const canSwitch = Boolean(me?.is_platform_staff) || organizations.length > 1;

  const currentOrg = organizations.find((org) => org.tenant_id === tenantId);
  const organizationName = currentOrg?.tenant_name;

  // Derive plan synchronously where possible
  const currentPlan = platform
    ? "Platform"
    : (currentOrg?.plan_label ?? fetchedPlan);

  // Resolve plan asynchronously from quota when not already known
  useEffect(() => {
    if (platform || currentOrg?.plan_label || !tenantId) return;
    let active = true;
    void api
      .tenantQuota(tenantId)
      .then((quota) => {
        if (active && quota?.plan) {
          setFetchedPlan(quota.plan);
        }
      })
      .catch(() => {
        /* Keep as null */
      });
    return () => {
      active = false;
    };
  }, [tenantId, platform, currentOrg?.plan_label]);

  // Handle click outside to close popover
  useEffect(() => {
    if (!isOpen) return;
    function handleClickOutside(event: MouseEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setIsOpen(false);
        setQuery("");
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setIsOpen(false);
        setQuery("");
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen]);

  // Focus search input when popover opens
  useEffect(() => {
    if (isOpen) {
      setTimeout(() => {
        searchInputRef.current?.focus();
      }, 50);
    }
  }, [isOpen]);

  const selectWorkspace = useCallback(
    (id: string) => {
      const archived =
        me?.is_platform_staff &&
        staffOrganizations?.some(
          (org) => org.id === id && org.status === "archived",
        );
      setIsOpen(false);
      setQuery("");
      onCloseDrawer?.();
      router.push(
        switchTarget({
          pathname,
          currentTenantId: tenantId,
          nextTenantId: id,
          isStaff: Boolean(me?.is_platform_staff),
          archived: Boolean(archived),
        }),
      );
    },
    [
      me?.is_platform_staff,
      staffOrganizations,
      onCloseDrawer,
      router,
      pathname,
      tenantId,
    ],
  );

  const workspaceLabel = platform
    ? "Platform admin"
    : tenantId
      ? `${organizationName ?? "Workspace"} · ${roleLabel ?? "Checking access"}`
      : "Your organizations";

  const workspaceInitial = (
    platform ? "P" : (organizationName ?? "W").trim().charAt(0) || "W"
  ).toUpperCase();

  const selectId = place === "sidebar" ? "org-selector" : "org-selector-drawer";

  const filteredOrganizations = organizations.filter((org) => {
    const q = query.toLowerCase().trim();
    if (!q) return true;
    return (
      org.tenant_name.toLowerCase().includes(q) ||
      org.tenant_slug?.toLowerCase().includes(q)
    );
  });

  return (
    <div
      ref={containerRef}
      className={`workspace-switcher-wrapper ${platform ? "is-platform" : ""}`}
    >
      <button
        type="button"
        className={`workspace-switcher ${isOpen ? "is-active" : ""}`}
        aria-haspopup={canSwitch ? "dialog" : undefined}
        aria-expanded={canSwitch ? isOpen : undefined}
        aria-label={canSwitch ? "Switch organization" : "Current organization"}
        title={collapsed ? organizationName ?? workspaceLabel : undefined}
        onClick={() => canSwitch && setIsOpen(!isOpen)}
        data-switchable={canSwitch}
      >
        <span className="workspace-avatar" aria-hidden="true">
          {platform ? <Icon name="shield" size={14} /> : workspaceInitial}
        </span>
        <span className="workspace-meta">
          <span
            className="workspace-name"
            data-testid={place === "sidebar" ? "workspace-context" : undefined}
          >
            <span className="workspace-name-title">
              {platform ? "Platform admin" : (organizationName ?? "Workspace")}
            </span>
            {!platform && roleLabel && (
              <span className="sr-only"> · {roleLabel}</span>
            )}
          </span>
          <span className="workspace-badge-row">
            {currentPlan && !platform && (
              <span className="workspace-plan-pill" data-plan={currentPlan.toLowerCase()}>
                {currentPlan.toUpperCase()}
              </span>
            )}
            <span
              className="workspace-role-text"
              data-testid={
                platform && place === "sidebar"
                  ? "platform-staff-badge"
                  : undefined
              }
            >
              {platform
                ? "Platform staff"
                : tenantId
                  ? roleLabel
                    ? `${roleLabel.charAt(0).toUpperCase() + roleLabel.slice(1)}`
                    : "Member"
                  : "Choose workspace"}
            </span>
          </span>
        </span>
        {canSwitch && (
          <Icon
            name="chevrons-up-down"
            className={`workspace-chevron ${isOpen ? "is-rotated" : ""}`}
          />
        )}
      </button>

      {/* Hidden select kept for automated test harnesses and fallback tools */}
      {canSwitch && (
      <select
        id={selectId}
        className="sr-only"
        aria-label="Organization selector"
        tabIndex={-1}
        value={tenantId ?? ""}
        onChange={(event) => selectWorkspace(event.target.value)}
      >
        {!tenantId && <option value="">Switch organization</option>}
        {organizations.map((m) => (
          <option key={m.tenant_id} value={m.tenant_id}>
            {m.tenant_name}
          </option>
        ))}
      </select>
      )}

      {/* Popover Menu (Linear / Slack style) */}
      {isOpen && canSwitch && (
        <div
          className={`workspace-popover ${collapsed ? "is-rail" : ""}`}
          role="dialog"
          aria-label="Switch workspace"
        >
          {/* Popover Header with Current Workspace */}
          <div className="workspace-popover-header">
            <span className="popover-avatar" aria-hidden="true">
              {platform ? <Icon name="shield" size={16} /> : workspaceInitial}
            </span>
            <div className="popover-header-meta">
              <strong className="popover-title">
                {platform ? "Platform Console" : (organizationName ?? "Workspace")}
              </strong>
              <div className="popover-tags">
                {currentPlan && !platform && (
                  <span className="workspace-plan-pill" data-plan={currentPlan.toLowerCase()}>
                    {currentPlan.toUpperCase()}
                  </span>
                )}
                <span className="popover-role-tag">
                  {platform ? "Staff console" : (roleLabel ?? "Member")}
                </span>
              </div>
            </div>
          </div>

          {/* Quick Filter Search */}
          {organizations.length > 2 && (
            <div className="workspace-popover-search">
              <Icon name="search" size={14} className="search-icon" />
              <input
                ref={searchInputRef}
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search organizations…"
                aria-label="Filter organizations"
              />
              {query && (
                <button
                  type="button"
                  className="search-clear"
                  onClick={() => setQuery("")}
                  aria-label="Clear search"
                >
                  ×
                </button>
              )}
            </div>
          )}

          {/* Organizations List */}
          <div className="workspace-popover-list" role="listbox">
            <div className="popover-section-label">
              <span>Workspaces</span>
              <span className="popover-count">{filteredOrganizations.length}</span>
            </div>

            {filteredOrganizations.length === 0 ? (
              <p className="popover-empty">No matching organizations.</p>
            ) : (
              filteredOrganizations.map((org) => {
                const isSelected = org.tenant_id === tenantId;
                const initial = org.tenant_name.trim().charAt(0).toUpperCase() || "O";
                return (
                  <button
                    key={org.tenant_id}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    className={`popover-item ${isSelected ? "is-selected" : ""}`}
                    onClick={() => selectWorkspace(org.tenant_id)}
                  >
                    <span className="popover-item-avatar" aria-hidden="true">
                      {initial}
                    </span>
                    <span className="popover-item-info">
                      <span className="popover-item-name">{org.tenant_name}</span>
                      {org.plan_label && (
                        <span className="popover-item-sub">
                          {org.plan_label} · {org.status}
                        </span>
                      )}
                    </span>
                    {isSelected && (
                      <span className="popover-check" aria-hidden="true">
                        <Icon name="check" size={14} />
                      </span>
                    )}
                  </button>
                );
              })
            )}
          </div>

          {/* Popover Footer Quick Actions */}
          <div className="workspace-popover-footer">
            <Link
              href={platform ? "/platform#create-organization" : "/app"}
              className="popover-action"
              onClick={() => {
                setIsOpen(false);
                onCloseDrawer?.();
              }}
            >
              <Icon name="plus" size={14} />
              <span>Create or join organization</span>
            </Link>

            {tenantId && canAdmin && !platform && (
              <Link
                href={`/app/${tenantId}/settings/members`}
                className="popover-action"
                onClick={() => {
                  setIsOpen(false);
                  onCloseDrawer?.();
                }}
              >
                <Icon name="settings" size={14} />
                <span>Team & organization settings</span>
              </Link>
            )}

            {me?.is_platform_staff && !platform && (
              <Link
                href="/platform"
                className="popover-action"
                onClick={() => {
                  setIsOpen(false);
                  onCloseDrawer?.();
                }}
              >
                <Icon name="shield" size={14} />
                <span>Platform admin console</span>
              </Link>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
