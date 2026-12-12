"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { PageHeader } from "@/lib/ui";

/**
 * D4a: Facebook comment campaigns are the native automations, kept in one place
 * (`/app/{tenant}/automations`); this tab only points there. D8: Many's campaign list is gone.
 */
export default function FacebookCampaignsPage() {
  const params = useParams<{ tenant: string }>();
  return (
    <div data-testid="fb-campaigns-moved">
      <PageHeader
        title="Facebook campaigns"
        purpose="Comment campaigns now live with every other automation."
      />
      <p>
        <Link href={`/app/${params.tenant}/automations`}>Open Automations</Link>
      </p>
    </div>
  );
}
