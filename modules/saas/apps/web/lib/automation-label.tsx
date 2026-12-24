import type { AutomationLabel } from "@/lib/api";

const PLATFORM: Record<string, string> = {
  instagram: "Instagram automation",
  facebook: "Facebook automation",
};

/** Who a stored automation row speaks for: the customer's comment and button tap, or us. */
export function isCustomerAction(label: AutomationLabel | null | undefined) {
  return label?.kind === "comment" || label?.kind === "tap";
}

const KIND: Record<AutomationLabel["kind"], string> = {
  comment: "Comment on your post",
  follow_card: "Follow card",
  tap: "Tapped the button",
  message: "Private message",
};

export function automationKind(label: AutomationLabel): string {
  return KIND[label.kind] ?? "Automation message";
}

/** "Instagram automation: Price DM". The name is the client's own text (any direction). */
export function AutomationName({ label }: { label: AutomationLabel }) {
  return (
    <>
      {PLATFORM[label.platform] ?? "Automation"}: <bdi>{label.name}</bdi>
    </>
  );
}
