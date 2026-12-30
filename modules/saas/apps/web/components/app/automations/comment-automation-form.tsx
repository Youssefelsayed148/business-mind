"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  MESSAGE_VARIABLES,
  parseKeywords,
  unknownVariables,
  usesVariable,
} from "@/lib/automation-message";
import {
  createAutomation,
  type AutomationMatchType,
  type AutomationPlatform,
} from "@/lib/meta/automations";
import {
  FollowCardFields,
  readFollowCard,
} from "@/lib/meta/components/follow-card-fields";
import { META_COPY } from "@/lib/meta/copy";
import type { MetaAccount } from "@/lib/meta/types";
import { Field, LinkButton, Notice } from "@/lib/ui";

import { MessagePreview } from "./message-preview";
import { PLATFORM_LABEL, PlatformIcon } from "./platform-tag";

const MATCH_OPTIONS: { value: AutomationMatchType; label: string }[] = [
  { value: "contains", label: "Contains the word" },
  { value: "exact", label: "Is exactly the word" },
  { value: "starts_with", label: "Starts with the word" },
];

const CHOICE =
  "relative m-0 flex cursor-pointer items-center gap-3 rounded-lg border border-border p-3 has-[:checked]:border-[var(--accent)] has-[:checked]:bg-[var(--accent-soft)]";

function Step({
  number,
  title,
  children,
}: {
  number: number;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2 data-slot="step-title" className="m-0 text-base font-semibold">
            {number}. {title}
          </h2>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">{children}</CardContent>
    </Card>
  );
}

/**
 * New comment automation: where it runs, what triggers it and what it sends, with a preview
 * beside the form. It is always saved as a draft; turning it on is a separate step.
 */
export function CommentAutomationForm({
  tenantId,
  accounts,
  preferredPlatform,
}: {
  tenantId: string;
  accounts: MetaAccount[];
  preferredPlatform?: AutomationPlatform;
}) {
  const router = useRouter();
  const list = `/app/${tenantId}/automations`;
  const [accountId, setAccountId] = useState(
    () =>
      (
        accounts.find((account) => account.platform === preferredPlatform) ??
        accounts[0]
      ).id,
  );
  const [keywordText, setKeywordText] = useState("");
  const [matchType, setMatchType] = useState<AutomationMatchType>("contains");
  const [message, setMessage] = useState("");
  const [link, setLink] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [followFirst, setFollowFirst] = useState(false);
  const [creating, setCreating] = useState(false);
  const messageField = useRef<HTMLTextAreaElement>(null);

  const keywords = parseKeywords(keywordText);
  const unknown = unknownVariables(message);
  const account = accounts.find((item) => item.id === accountId);
  // Meta only shares follow status on Instagram.
  const askFollow = followFirst && account?.platform === "instagram";

  function insert(variable: string) {
    const field = messageField.current;
    const token = `{{${variable}}}`;
    const start = field?.selectionStart ?? message.length;
    const end = field?.selectionEnd ?? message.length;
    setMessage(message.slice(0, start) + token + message.slice(end));
    requestAnimationFrame(() => {
      field?.focus();
      field?.setSelectionRange(start + token.length, start + token.length);
    });
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError(null);
    setCreating(true);
    try {
      const created = await createAutomation(tenantId, {
        account_id: accountId,
        name: name.trim(),
        message_template: message,
        keywords,
        match_type: matchType,
        ...(link.trim() ? { link_url: link.trim() } : {}),
        ...(askFollow
          ? { delivery_mode: "follow_prompt" as const, ...readFollowCard(form) }
          : {}),
      });
      router.push(`${list}/${created.id}`);
    } catch (caught) {
      setError(
        caught instanceof Error && caught.message
          ? caught.message
          : "The change could not be saved.",
      );
      setCreating(false);
    }
  }

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <form
        onSubmit={create}
        data-testid="automation-create"
        className="flex min-w-0 flex-col gap-4"
      >
        <Step number={2} title="Where it runs">
          <div
            role="radiogroup"
            aria-label="Page or account"
            className="grid grid-cols-[minmax(0,1fr)] gap-2 sm:grid-cols-2"
          >
            {accounts.map((item) => (
              <label key={item.id} data-slot="choice" className={CHOICE}>
                <input
                  type="radio"
                  name="account_id"
                  data-slot="choice-radio"
                  className="accent-[var(--accent)]"
                  value={item.id}
                  checked={accountId === item.id}
                  onChange={() => setAccountId(item.id)}
                />
                <PlatformIcon platform={item.platform as AutomationPlatform} />
                <span className="min-w-0">
                  <span className="block truncate font-medium">
                    <bdi>{item.display_name}</bdi>
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {PLATFORM_LABEL[item.platform]}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </Step>

        <Step number={3} title="When it starts">
          <Field
            label="Keywords"
            hint="Separate keywords with commas, for example: price, menu"
          >
            {(control) => (
              <Input
                {...control}
                value={keywordText}
                onChange={(event) => setKeywordText(event.target.value)}
              />
            )}
          </Field>
          {keywords.length > 0 && (
            <p data-slot="keyword-chips" className="m-0 flex flex-wrap gap-1">
              {keywords.map((keyword) => (
                <Badge key={keyword} variant="secondary">
                  <bdi>{keyword}</bdi>
                </Badge>
              ))}
            </p>
          )}
          <div
            role="radiogroup"
            aria-label="How the comment must match"
            className="grid gap-2 sm:grid-cols-3"
          >
            {MATCH_OPTIONS.map((option) => (
              <label key={option.value} data-slot="choice" className={CHOICE}>
                <input
                  type="radio"
                  name="match_type"
                  data-slot="choice-radio"
                  className="accent-[var(--accent)]"
                  value={option.value}
                  checked={matchType === option.value}
                  onChange={() => setMatchType(option.value)}
                />
                <span>{option.label}</span>
              </label>
            ))}
          </div>
          <p data-slot="scope-note" className="m-0 text-xs text-muted-foreground">
            It answers comments on any post.
            {account?.platform === "instagram" &&
              " After saving you can limit it to one post."}
          </p>
        </Step>

        <Step number={4} title="What it sends">
          <Field
            label="Private message"
            error={
              unknown.length
                ? `Not a known placeholder: ${unknown.join(", ")}`
                : undefined
            }
          >
            {(control) => (
              <Textarea
                {...control}
                ref={messageField}
                rows={4}
                maxLength={1000}
                value={message}
                onChange={(event) => setMessage(event.target.value)}
              />
            )}
          </Field>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">Insert</span>
            {MESSAGE_VARIABLES.map((variable) => (
              <Button
                key={variable}
                type="button"
                variant="outline"
                size="xs"
                onClick={() => insert(variable)}
              >
                {`{{${variable}}}`}
              </Button>
            ))}
          </div>
          <Field
            label="Link (optional)"
            hint="Shown where the message says {{link}}."
            error={
              !link.trim() && usesVariable(message, "link")
                ? "The message uses {{link}}, but there is no link yet."
                : undefined
            }
          >
            {(control) => (
              <Input
                {...control}
                type="url"
                dir="ltr"
                maxLength={2000}
                placeholder="https://"
                value={link}
                onChange={(event) => setLink(event.target.value)}
              />
            )}
          </Field>
        </Step>

        {account?.platform === "instagram" && (
          <Step number={5} title="Who gets it">
            <label data-slot="choice" className={CHOICE}>
              <input
                type="checkbox"
                className="accent-[var(--accent)]"
                data-testid="automation-follow-first"
                checked={followFirst}
                onChange={(event) => setFollowFirst(event.target.checked)}
              />
              <span>
                <span className="block font-medium">
                  {META_COPY.instagramAutomation.mode.follow_prompt}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {META_COPY.instagramAutomation.modeHint}
                </span>
              </span>
            </label>
            {askFollow && <FollowCardFields required />}
          </Step>
        )}

        <Step
          number={account?.platform === "instagram" ? 6 : 5}
          title="Name and save"
        >
          <Field label="Name" required hint="Only your team sees it.">
            {(control) => (
              <Input
                {...control}
                required
                maxLength={255}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            )}
          </Field>
          {error && <Notice message={error} tone="error" scope="item" />}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={creating || unknown.length > 0}>
              Create as draft
            </Button>
            <LinkButton variant="ghost" href={list}>
              Cancel
            </LinkButton>
            <span className="text-xs text-muted-foreground">
              Nothing is sent until you turn it on.
            </span>
          </div>
        </Step>
      </form>
      <div className="lg:sticky lg:top-4">
        <MessagePreview
          name={name}
          template={message}
          keywords={keywords}
          link={link.trim()}
          matchType={matchType}
        />
      </div>
    </div>
  );
}
