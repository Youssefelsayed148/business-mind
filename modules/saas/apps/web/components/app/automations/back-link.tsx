import { ArrowLeft } from "lucide-react";

import { LinkButton } from "@/lib/ui";

export function BackLink({ href }: { href: string }) {
  return (
    <LinkButton variant="ghost" size="sm" href={href} className="self-start">
      <ArrowLeft aria-hidden="true" className="size-4 rtl:rotate-180" />
      Back to automations
    </LinkButton>
  );
}
