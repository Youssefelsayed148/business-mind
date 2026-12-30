"use client";

import { useEffect, useMemo, useState } from "react";

import {
  getAgentStore,
  isNotAvailable,
  putAgentSettings,
  type AgentSettings,
} from "@/lib/agent-api";
import { useAgent } from "@/lib/agent-state";
import {
  AUTONOMY_OPTIONS,
  groupByTier,
  limitLabel,
  parseLimits,
  storeIsConnected,
  tierLabel,
  toolLabel,
  toolLock,
  toolsToSave,
  type Autonomy,
} from "@/lib/agent-ui";
import {
  Button,
  Field,
  FormSection,
  Notice,
  PageHeader,
  StatusBadge,
  Switch,
} from "@/lib/ui";

interface Draft {
  enabled: boolean;
  autonomy: Autonomy;
  tools: Set<string>;
  limits: Record<string, string>;
}

function draftFrom(settings: AgentSettings): Draft {
  const limits: Record<string, string> = {};
  for (const key of settings.limit_keys)
    limits[key] =
      settings.limits[key] === undefined ? "" : String(settings.limits[key]);
  return {
    enabled: settings.enabled,
    autonomy: settings.autonomy,
    tools: new Set(settings.tools),
    limits,
  };
}

/** /agent: overview and settings. Owners and admins change them; others only read. */
export default function AgentSettingsPage() {
  const { tenantId, load, setSettings } = useAgent();
  const settings = load.kind === "ready" ? load.settings : null;
  const [draft, setDraft] = useState<Draft | null>(
    settings ? draftFrom(settings) : null,
  );
  const [storeConnected, setStoreConnected] = useState(false);
  const [readOnly, setReadOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{
    tone: "info" | "error";
    text: string;
  } | null>(null);
  const [badLimit, setBadLimit] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getAgentStore(tenantId)
      .then((store) => live && setStoreConnected(storeIsConnected(store)))
      .catch(() => live && setStoreConnected(false));
    return () => {
      live = false;
    };
  }, [tenantId]);

  const groups = useMemo(
    () => (settings ? groupByTier(settings.catalog) : []),
    [settings],
  );
  if (!settings || !draft) return null;

  const update = (change: Partial<Draft>) => {
    setMessage(null);
    setDraft({ ...draft, ...change });
  };

  async function save() {
    if (!settings || !draft) return;
    const parsed = parseLimits(settings.limit_keys, draft.limits);
    if (!parsed.ok) {
      setBadLimit(parsed.key);
      return;
    }
    setBadLimit(null);
    setBusy(true);
    setMessage(null);
    try {
      const saved = await putAgentSettings(tenantId, {
        enabled: draft.enabled,
        autonomy: draft.autonomy,
        tools: toolsToSave(settings.catalog, draft.tools),
        limits: parsed.limits,
      });
      setSettings(saved);
      setDraft(draftFrom(saved));
      setMessage({ tone: "info", text: "Agent settings saved." });
    } catch (error) {
      if (isNotAvailable(error)) {
        setReadOnly(true);
        setDraft(draftFrom(settings));
      } else {
        setMessage({
          tone: "error",
          text: "The settings could not be saved. Check the values and try again.",
        });
      }
    } finally {
      setBusy(false);
    }
  }

  const locked = readOnly || busy;
  return (
    <>
      <PageHeader
        title="Customer-service agent"
        purpose="One agent answers your customers on the website, WhatsApp, Messenger and Instagram."
        actions={
          <StatusBadge
            value={settings.enabled ? "active" : "paused"}
            data-testid="agent-state"
          >
            {settings.enabled ? `On (${settings.autonomy})` : "Off"}
          </StatusBadge>
        }
      />
      {readOnly ? (
        <div data-testid="agent-read-only">
          <Notice message="You can view but not change these settings. Owners and admins can change them." />
        </div>
      ) : (
        <p className="muted agent-who">
          Owners and admins can change these settings. Every change is recorded
          in the audit log.
        </p>
      )}
      {message && (
        <Notice tone={message.tone} message={message.text} scope="item" />
      )}

      <form
        className="agent-settings"
        onSubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        <FormSection
          title="Agent"
          description="Turn the agent on for this organization. When it is off, customers get today's answers."
        >
          <Switch
            checked={draft.enabled}
            disabled={locked}
            onChange={(enabled) => update({ enabled })}
            label="Agent on"
            data-testid="agent-enabled"
          />
        </FormSection>

        <FormSection
          title="How much the agent may do"
          description="Start with Shadow and move up when you trust the drafts."
        >
          <fieldset className="agent-autonomy" disabled={locked}>
            <legend className="sr-only">Autonomy level</legend>
            {AUTONOMY_OPTIONS.map((option) => (
              <label
                key={option.value}
                className="agent-choice"
                data-checked={
                  draft.autonomy === option.value ? "true" : "false"
                }
              >
                <input
                  type="radio"
                  name="autonomy"
                  value={option.value}
                  checked={draft.autonomy === option.value}
                  onChange={() => update({ autonomy: option.value })}
                />
                <span>
                  <strong>{option.label}</strong>
                  <small className="field-hint">{option.explain}</small>
                </span>
              </label>
            ))}
          </fieldset>
        </FormSection>

        <FormSection
          title="Tools"
          description="What the agent may use. The customer confirms every change to an order."
        >
          {!storeConnected && (
            <p className="muted" data-testid="agent-no-store">
              No store is connected, so store tools are off. Connect one under
              Store.
            </p>
          )}
          {groups.map((group) => {
            const label = tierLabel(group.tier);
            return (
              <div
                key={group.tier}
                className="agent-tool-group"
                data-testid={`agent-tier-${group.tier}`}
              >
                <h3>{label.title}</h3>
                {label.hint && <p className="field-hint">{label.hint}</p>}
                {group.tools.map((tool) => {
                  const lock = toolLock(tool, storeConnected);
                  const on = tool.always_on || draft.tools.has(tool.name);
                  return (
                    <Switch
                      key={tool.name}
                      data-testid={`agent-tool-${tool.name}`}
                      checked={tool.always_on ? true : on && !lock.locked}
                      disabled={locked || lock.locked}
                      label={toolLabel(tool.name)}
                      hint={lock.reason || undefined}
                      onChange={(next) => {
                        const tools = new Set(draft.tools);
                        if (next) tools.add(tool.name);
                        else tools.delete(tool.name);
                        update({ tools });
                      }}
                    />
                  );
                })}
              </div>
            );
          })}
        </FormSection>

        <FormSection
          title="Business limits"
          description="Leave a field empty for no limit. Anything over a limit goes to a person."
        >
          <div className="agent-limits">
            {settings.limit_keys.map((key) => {
              const label = limitLabel(key);
              return (
                <Field
                  key={key}
                  label={label.label}
                  hint={label.hint}
                  error={
                    badLimit === key
                      ? "Use a whole number from 0 to 10,000,000, or leave it empty."
                      : undefined
                  }
                >
                  {(control) => (
                    <input
                      {...control}
                      data-testid={`agent-limit-${key}`}
                      type="number"
                      inputMode="numeric"
                      min={0}
                      max={10000000}
                      step={1}
                      disabled={locked}
                      value={draft.limits[key] ?? ""}
                      onChange={(event) =>
                        update({
                          limits: {
                            ...draft.limits,
                            [key]: event.target.value,
                          },
                        })
                      }
                    />
                  )}
                </Field>
              );
            })}
          </div>
        </FormSection>

        {!readOnly && (
          <div className="action-row">
            <Button type="submit" disabled={busy} data-testid="agent-save">
              {busy ? "Saving..." : "Save settings"}
            </Button>
          </div>
        )}
      </form>
    </>
  );
}
