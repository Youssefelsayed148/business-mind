"use client";

import { usePathname } from "next/navigation";

const ROUTES: [RegExp, string][] = [
  [/^\/platform\/many$/, "Channels overview"],
  [/^\/platform\/leads$/, "Leads"],
  [/^\/platform\/messages$/, "Messages"],
  [/^\/platform\/logs$/, "Logs"],
  [/^\/platform\/instagram\/accounts$/, "Instagram accounts"],
  [/^\/platform\/instagram\/campaigns\/new$/, "New Instagram campaign"],
  [
    /^\/platform\/instagram\/campaigns\/[^/]+\/stats$/,
    "Instagram campaign stats",
  ],
  [/^\/platform\/instagram\/campaigns\/[^/]+$/, "Instagram campaign"],
  [/^\/platform\/instagram\/campaigns$/, "Instagram campaigns"],
  [/^\/platform\/instagram\/conversations$/, "Instagram conversations"],
  [/\/whatsapp\/contacts$/, "WhatsApp contacts"],
  [/\/whatsapp\/templates$/, "WhatsApp templates"],
  [/\/whatsapp\/campaigns\/new$/, "New WhatsApp campaign"],
  [/\/whatsapp\/campaigns\/[^/]+$/, "WhatsApp campaign"],
  [/\/whatsapp\/campaigns$/, "WhatsApp campaigns"],
  [/\/whatsapp\/health$/, "WhatsApp health"],
  [/\/whatsapp\/qr-codes$/, "WhatsApp QR codes"],
  [/\/facebook\/campaigns$/, "Facebook campaigns"],
  [/\/facebook\/pages$/, "Facebook Pages"],
  [/\/app\/[^/]+\/instagram\/accounts\/[^/]+$/, "Instagram account"],
  [/\/app\/[^/]+\/instagram\/accounts$/, "Instagram accounts"],
  [/\/app\/[^/]+\/instagram\/automations$/, "Instagram automations"],
  [/^\/connect\/instagram$/, "Connecting Instagram"],
  [/\/automations\/new$/, "New automation"],
  [/\/automations$/, "Automations"],
  [/\/assistant$/, "Assistant"],
  [/^\/opt-in\/[^/]+$/, "Confirm WhatsApp messages"],
  [/^\/moved$/, "Page moved"],
  [/^\/accounts$/, "Accounts"],
  [/^\/platform\/members\/[^/]+$/, "Member details"],
  [/^\/platform\/members$/, "Members"],
  [/^\/$/, "Welcome"],
  [/^\/login$/, "Sign in"],
  [/^\/privacy$/, "Privacy"],
  [/^\/data-deletion$/, "Data deletion"],
  [/^\/terms$/, "Terms of use"],
  [/^\/register$/, "Create account"],
  [/^\/accept-invite$/, "Accept invitation"],
  [/^\/widget\/sample$/, "Widget sample"],
  [/^\/widget\/frame$/, "Chat"],
  [/^\/platform\/clients\/[^/]+$/, "Organization details"],
  [/^\/platform\/operations$/, "Platform operations"],
  [/^\/platform\/change-requests$/, "Change requests"],
  [/^\/platform$/, "Organizations"],
  [/^\/app$/, "Workspaces"],
  [/^\/app\/[^/]+$/, "Overview"],
  [/^\/app\/[^/]+\/setup$/, "Setup"],
  [/\/settings\/members$/, "Team"],
  [/\/settings\/data$/, "Data and audit"],
  [/\/settings\/requests$/, "Request a change"],
  [/\/settings\/billing$/, "Billing"],
  [/\/settings\/upgrade$/, "Plans"],
  [/\/settings\/payment-needed$/, "Payment needed"],
  [/\/inbox\/[^/]+$/, "Conversation · Inbox"],
  [/\/inbox$/, "Inbox"],
  [/\/contacts\/links$/, "People across channels"],
  [/^\/platform\/audit$/, "Audit trail"],
  [/^\/platform\/plans$/, "Plans and quotas"],
  [/^\/platform\/signups$/, "Signups"],
  [/\/contacts\/[^/]+$/, "Contact details"],
  [/\/contacts$/, "Contacts"],
  [/\/analytics$/, "Insights"],
  [/\/conversations\/[^/]+$/, "Conversation"],
  [/\/conversations$/, "Conversations"],
  [/\/bots$/, "Bots"],
  [/\/overview$/, "Bot overview"],
  [/\/knowledge$/, "Knowledge"],
  [/\/playground$/, "Playground"],
  [/\/settings$/, "Bot settings"],
  [/\/install$/, "Install"],
  [/\/channels$/, "Channels"],
];

/** The name of the page at `pathname`, or undefined when the address is not one of the known pages. */
export function pageLabel(pathname: string): string | undefined {
  return ROUTES.find(([pattern]) => pattern.test(pathname))?.[1];
}

export default function PageTitle() {
  const pathname = usePathname();
  const label = pageLabel(pathname);
  return (
    <title>
      {label ? `${label} · Business Mind` : "Business Mind"}
    </title>
  );
}
