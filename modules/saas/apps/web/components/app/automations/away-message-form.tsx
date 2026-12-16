"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  AWAY_CHANNEL_LABEL,
  AWAY_DAYS,
  awayHours,
  awayInput,
  getAwayMessage,
  saveAwayMessage,
  type AwayBotBehaviour,
  type AwayChannel,
  type AwayMessage,
  type AwayMessageInput,
} from "@/lib/away";
import { Field, Loading, Notice } from "@/lib/ui";

const CHOICE =
  "relative m-0 flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3 has-[:checked]:border-[var(--accent)] has-[:checked]:bg-[var(--accent-soft)]";

const BOT_OPTIONS: {
  value: AwayBotBehaviour;
  title: string;
  description: string;
}[] = [
  {
    value: "answer",
    title: "Bot keeps answering",
    description:
      "The away message goes only to chats that need a person, or where the bot is off.",
  },
  {
    value: "quiet",
    title: "Bot stays quiet",
    description:
      "Outside working hours customers get only the away message, and the chat waits for your team.",
  },
];

function timeZones(current: string): string[] {
  const all = Intl.supportedValuesOf("timeZone");
  return all.includes(current) ? all : [current, ...all];
}

function errorText(caught: unknown): string {
  return caught instanceof Error && caught.message
    ? caught.message
    : "The change could not be saved.";
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2 data-slot="step-title" className="m-0 text-base font-semibold">
            {title}
          </h2>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">{children}</CardContent>
    </Card>
  );
}

/** Loads the organization's away message, then edits it. */
export function AwayMessageForm({
  tenantId,
  canManage,
}: {
  tenantId: string;
  canManage: boolean;
}) {
  const [rule, setRule] = useState<AwayMessage | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAwayMessage(tenantId).then(
      (loaded) => {
        if (!cancelled) setRule(loaded);
      },
      (caught: unknown) => {
        if (!cancelled) setFailed(errorText(caught));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [tenantId]);

  if (failed) return <Notice message={failed} tone="error" />;
  if (!rule) return <Loading />;
  return <Editor tenantId={tenantId} canManage={canManage} initial={rule} />;
}

function Editor({
  tenantId,
  canManage,
  initial,
}: {
  tenantId: string;
  canManage: boolean;
  initial: AwayMessage;
}) {
  const [rule, setRule] = useState<AwayMessageInput>(() => ({
    ...awayInput(initial),
    // Setting it up for the first time: saving is meant to switch it on.
    enabled: initial.configured ? initial.enabled : canManage,
  }));
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);

  function change(next: Partial<AwayMessageInput>) {
    setSaved(false);
    setRule((current) => ({ ...current, ...next }));
  }

  const missing = [
    !rule.days.length && "Pick at least one working day.",
    (!rule.start_time || !rule.end_time) && "Set the opening and closing time.",
    rule.start_time &&
      rule.start_time === rule.end_time &&
      "Opening and closing time must differ.",
    !rule.channels.length && "Pick at least one channel.",
    !(rule.message_en.trim() || rule.message_ar.trim()) &&
      "Write the message in English or Arabic.",
  ].filter((item): item is string => Boolean(item));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (missing.length) return;
    setError(null);
    setSaving(true);
    try {
      setRule(awayInput(await saveAwayMessage(tenantId, rule)));
      setSaved(true);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <form
        onSubmit={save}
        data-testid="away-form"
        className="flex min-w-0 flex-col gap-4"
      >
        <fieldset
          data-slot="away-fields"
          disabled={!canManage}
          className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0"
        >
          <Card>
            <CardContent className="flex items-center justify-between gap-3">
              <span>
                <span className="block font-medium">Send the away message</span>
                <span className="block text-xs text-muted-foreground">
                  At most once every 12 hours to the same customer.
                </span>
              </span>
              <Switch
                checked={rule.enabled}
                disabled={!canManage}
                onCheckedChange={(enabled) => change({ enabled })}
                aria-label="Send the away message"
              />
            </CardContent>
          </Card>

          <Section title="Working hours">
            <div
              role="group"
              aria-label="Working days"
              className="flex flex-wrap gap-1"
            >
              {AWAY_DAYS.map((day) => {
                const on = rule.days.includes(day.value);
                return (
                  <Button
                    key={day.value}
                    type="button"
                    size="sm"
                    variant={on ? "default" : "outline"}
                    aria-pressed={on}
                    onClick={() =>
                      change({
                        days: on
                          ? rule.days.filter((value) => value !== day.value)
                          : [...rule.days, day.value],
                      })
                    }
                  >
                    {day.label}
                  </Button>
                );
              })}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Opens at">
                {(control) => (
                  <Input
                    {...control}
                    type="time"
                    value={rule.start_time}
                    onChange={(event) =>
                      change({ start_time: event.target.value })
                    }
                  />
                )}
              </Field>
              <Field label="Closes at">
                {(control) => (
                  <Input
                    {...control}
                    type="time"
                    value={rule.end_time}
                    onChange={(event) =>
                      change({ end_time: event.target.value })
                    }
                  />
                )}
              </Field>
            </div>
            <Field label="Time zone">
              {(control) => (
                <select
                  {...control}
                  data-slot="select-native"
                  className="h-9 w-full rounded-lg border border-input bg-background px-2.5 text-sm text-foreground"
                  value={rule.timezone}
                  onChange={(event) => change({ timezone: event.target.value })}
                >
                  {timeZones(rule.timezone).map((zone) => (
                    <option key={zone} value={zone}>
                      {zone}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            {rule.end_time < rule.start_time && (
              <p className="m-0 text-xs text-muted-foreground">
                Closing time is earlier than opening time, so the shift runs
                past midnight.
              </p>
            )}
          </Section>

          <Section title="Message">
            <Field label="English">
              {(control) => (
                <Textarea
                  {...control}
                  dir="ltr"
                  rows={3}
                  maxLength={900}
                  placeholder="Thanks for your message. We are closed now and will reply when we open."
                  value={rule.message_en}
                  onChange={(event) =>
                    change({ message_en: event.target.value })
                  }
                />
              )}
            </Field>
            <Field
              label="Arabic"
              hint="Customers who write in Arabic get this one. If one language is empty, the other is sent."
            >
              {(control) => (
                <Textarea
                  {...control}
                  dir="rtl"
                  lang="ar"
                  rows={3}
                  maxLength={900}
                  placeholder="شكرا لرسالتك. نحن خارج مواعيد العمل وسنرد عليك عند بدء العمل."
                  value={rule.message_ar}
                  onChange={(event) =>
                    change({ message_ar: event.target.value })
                  }
                />
              )}
            </Field>
          </Section>

          <Section title="Channels">
            <div className="grid gap-2 sm:grid-cols-2">
              {(Object.keys(AWAY_CHANNEL_LABEL) as AwayChannel[]).map(
                (channel) => (
                  <label key={channel} data-slot="choice" className={CHOICE}>
                    <input
                      type="checkbox"
                      data-slot="choice-radio"
                      className="mt-1 accent-[var(--accent)]"
                      checked={rule.channels.includes(channel)}
                      onChange={(event) =>
                        change({
                          channels: event.target.checked
                            ? [...rule.channels, channel]
                            : rule.channels.filter((item) => item !== channel),
                        })
                      }
                    />
                    <span>
                      <span className="block font-medium">
                        {AWAY_CHANNEL_LABEL[channel]}
                      </span>
                      <span className="block text-xs text-muted-foreground">
                        {initial.connected_channels.includes(channel)
                          ? "Connected"
                          : "Not connected yet"}
                      </span>
                    </span>
                  </label>
                ),
              )}
            </div>
          </Section>

          <Section title="Your AI bot outside working hours">
            <div
              role="radiogroup"
              aria-label="Bot outside working hours"
              className="grid gap-2"
            >
              {BOT_OPTIONS.map((option) => (
                <label key={option.value} data-slot="choice" className={CHOICE}>
                  <input
                    type="radio"
                    name="bot_outside_hours"
                    data-slot="choice-radio"
                    className="mt-1 accent-[var(--accent)]"
                    checked={rule.bot_outside_hours === option.value}
                    onChange={() => change({ bot_outside_hours: option.value })}
                  />
                  <span>
                    <span className="block font-medium">{option.title}</span>
                    <span className="block text-xs text-muted-foreground">
                      {option.description}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          </Section>
        </fieldset>

        {error && <Notice message={error} tone="error" scope="item" />}
        {saved && <Notice message="Away message saved." />}
        {canManage ? (
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={saving || missing.length > 0}>
              {saving ? "Saving..." : "Save away message"}
            </Button>
            {missing.length > 0 && (
              <span
                data-testid="away-missing"
                className="text-xs text-muted-foreground"
              >
                {missing[0]}
              </span>
            )}
          </div>
        ) : (
          <p className="m-0 text-xs text-muted-foreground">
            Only a Manager or above can change this.
          </p>
        )}
      </form>

      <Section title="Preview">
        <p className="m-0 text-xs text-muted-foreground">
          Open {awayHours(rule)}. Outside these hours a customer gets:
        </p>
        {[
          { text: rule.message_en, dir: "ltr" as const },
          { text: rule.message_ar, dir: "rtl" as const },
        ].map((item) =>
          item.text.trim() ? (
            <p
              key={item.dir}
              dir={item.dir}
              data-slot="away-bubble"
              data-testid={`away-preview-${item.dir}`}
              className="m-0 rounded-2xl bg-[var(--accent-soft)] px-3 py-2 whitespace-pre-wrap [overflow-wrap:anywhere]"
            >
              {item.text}
            </p>
          ) : null,
        )}
        {!(rule.message_en.trim() || rule.message_ar.trim()) && (
          <p className="m-0 text-xs text-muted-foreground">
            Your message will show here.
          </p>
        )}
        {initial.configured && (
          <p className="m-0 text-xs text-muted-foreground">
            Sent {initial.sent_count} times so far.
          </p>
        )}
      </Section>
    </div>
  );
}
