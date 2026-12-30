"use client";

import Link from "next/link";
import { useId, useState } from "react";

import * as api from "@/lib/api";
import { Icon } from "@/lib/icons";
import { LOCK_TEXT, SETUP } from "@/lib/onboarding-copy";
import {
  checklistItems,
  GROUP_TEXT,
  settled,
  type ChecklistGroup,
  type ChecklistItem,
} from "@/lib/onboarding-items";
import { useSetup, type SetupAct } from "@/lib/use-setup";
import { Button } from "@/lib/ui";
import "@/app/onboarding-screen.css";

/** One group of items with its progress; collapsible. */
export function Checklist({
  tenant,
  group,
  items,
  act,
}: {
  tenant: string;
  group: ChecklistGroup;
  items: ChecklistItem[];
  act: SetupAct;
}) {
  // One line on a phone until it is tapped; open on wider screens. (Rendered after the setup
  // state has loaded, so reading the window here cannot mismatch the server markup.)
  const [open, setOpen] = useState(
    () =>
      typeof window === "undefined" ||
      !window.matchMedia("(max-width: 640px)").matches,
  );
  const id = useId();
  const count = items.filter(settled).length;
  const next = items.find((item) => !settled(item) && !item.lock);
  return (
    <section className="setup-list" data-testid={`checklist-${group}`} aria-labelledby={`${id}-title`}>
      <button
        type="button"
        className="setup-list-head"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        onClick={() => setOpen(!open)}
      >
        <span className="setup-list-heading">
          <strong id={`${id}-title`}>{GROUP_TEXT[group].title}</strong>
          <small>{SETUP.progress(count, items.length)}</small>
        </span>
        <span className="setup-list-bar" aria-hidden="true">
          <i style={{ inlineSize: `${(count / items.length) * 100}%` }} />
        </span>
        <Icon name="arrow-right" size={14} className="setup-list-chevron" />
      </button>
      <ul className="setup-list-items" id={`${id}-list`} hidden={!open}>
        {items.map((item) => (
          <li
            key={item.key}
            className="setup-list-item"
            data-status={item.done ? "done" : item.skipped ? "skipped" : "todo"}
            data-next={item === next || undefined}
            data-testid={`check-${item.key}`}
          >
            <span className="setup-list-mark" aria-hidden="true">
              {item.done && <Icon name="check" size={12} />}
            </span>
            <span className="setup-list-text">
              <strong>{item.title}</strong>
              <small>{item.lock && !item.done ? LOCK_TEXT[item.lock] : item.body}</small>
            </span>
            <span className="setup-list-actions">
              {item.done && <span className="setup-list-state">{SETUP.done}</span>}
              {item.skipped && !item.done && (
                <Button variant="quiet" onClick={() => act(() => api.setupUnskip(tenant, item.key))}>
                  {SETUP.unskip}
                </Button>
              )}
              {!settled(item) && (
                <>
                  <Button variant="quiet" onClick={() => act(() => api.setupSkip(tenant, item.key))}>
                    {SETUP.skip}
                  </Button>
                  {!item.lock && (
                    <Link className="setup-list-cta" href={item.href}>
                      {item.cta}
                    </Link>
                  )}
                </>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The checklists that belong to one screen. Admins only (the API answers 404 to others);
 * a finished group, a hidden guide or a turned-off wizard shows nothing.
 */
export function ScreenChecklist({ tenant, groups }: { tenant: string; groups: ChecklistGroup[] }) {
  const { state, act } = useSetup(tenant);
  if (!state?.steps || !state.checks || state.dismissed) return null;
  const open = groups
    .map((group) => ({ group, items: checklistItems(tenant, state, group) }))
    .filter(({ items }) => !items.every(settled));
  if (open.length === 0) return null;
  return (
    <div className="setup-list-stack">
      {open.map(({ group, items }) => (
        <Checklist key={group} tenant={tenant} group={group} items={items} act={act} />
      ))}
    </div>
  );
}
