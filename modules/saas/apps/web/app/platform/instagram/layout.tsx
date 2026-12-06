import type { ReactNode } from "react";

import { SectionTabs } from "@/lib/section-tabs";

/**
 * Instagram (platform staff): one sidebar item, its pages are tabs. The platform layout above
 * already refuses anyone who is not staff, server side. No Instagram send or receive code is
 * involved: this only frames the existing pages.
 */
export default function InstagramStaffLayout({
  children,
}: {
  children: ReactNode;
}) {
  const base = "/platform/instagram";
  return (
    <>
      <SectionTabs
        label="Instagram section"
        testId="ig-tabs"
        channel={{ key: "instagram", name: "Instagram" }}
        tabs={[
          { href: `${base}/accounts`, label: "Accounts" },
          { href: `${base}/campaigns`, label: "Campaigns" },
          { href: `${base}/conversations`, label: "Conversations" },
        ]}
      />
      {children}
    </>
  );
}
