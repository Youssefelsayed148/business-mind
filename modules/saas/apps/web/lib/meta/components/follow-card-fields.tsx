"use client";

import { Field } from "../../ui";
import type { AutomationInput } from "../automations";
import { META_COPY } from "../copy";

const COPY = META_COPY.instagramAutomation;
/** Meta's limits: longer card texts and button labels are refused. */
const CARD_TEXT_LIMIT = 80;
const BUTTON_LABEL_LIMIT = 20;

export type FollowCard = Pick<
  AutomationInput,
  | "follow_prompt_title"
  | "follow_prompt_description"
  | "follow_prompt_profile_url"
  | "follow_prompt_button_label"
  | "follow_prompt_profile_label"
>;

const FIELDS: {
  name: keyof FollowCard;
  label: string;
  hint?: string;
  testid: string;
  max: number;
  type?: "url";
  optional?: boolean;
  placeholder?: string;
}[] = [
  {
    name: "follow_prompt_title",
    label: COPY.followTitle,
    hint: COPY.followLimit,
    testid: "automation-follow-title",
    max: CARD_TEXT_LIMIT,
  },
  {
    name: "follow_prompt_description",
    label: COPY.followDescription,
    hint: COPY.followLimit,
    testid: "automation-follow-description",
    max: CARD_TEXT_LIMIT,
  },
  {
    name: "follow_prompt_profile_url",
    label: COPY.followProfileUrl,
    hint: COPY.followProfileHint,
    testid: "automation-follow-url",
    max: 2000,
    type: "url",
  },
  {
    name: "follow_prompt_profile_label",
    label: COPY.followProfileLabel,
    testid: "automation-follow-profile-label",
    max: BUTTON_LABEL_LIMIT,
    optional: true,
    placeholder: "Visit profile",
  },
  {
    name: "follow_prompt_button_label",
    label: COPY.followButtonLabel,
    hint: COPY.followButtonHint,
    testid: "automation-follow-button-label",
    max: BUTTON_LABEL_LIMIT,
    optional: true,
    placeholder: "I'm following!",
  },
];

/** The follow card's texts from a submitted form (empty means "not set"). */
export function readFollowCard(form: FormData): FollowCard {
  return Object.fromEntries(
    FIELDS.map(({ name }) => [name, String(form.get(name) ?? "").trim() || null]),
  );
}

/** The card a commenter gets before the message, shared by the new and edit forms. */
export function FollowCardFields({
  values,
  required = false,
}: {
  values?: FollowCard;
  required?: boolean;
}) {
  return FIELDS.map((field) => (
    <Field
      key={field.name}
      label={field.label}
      hint={field.hint}
      required={required && !field.optional}
    >
      {(control) => (
        <input
          {...control}
          name={field.name}
          type={field.type ?? "text"}
          dir={field.type === "url" ? "ltr" : "auto"}
          maxLength={field.max}
          required={required && !field.optional}
          placeholder={field.placeholder}
          data-testid={field.testid}
          defaultValue={values?.[field.name] ?? ""}
        />
      )}
    </Field>
  ));
}
