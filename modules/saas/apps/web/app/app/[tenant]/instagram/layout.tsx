"use client";

import { useParams } from "next/navigation";
import type { ReactNode } from "react";

import { useMetaNative } from "@/lib/meta";
import { SectionTabs } from "@/lib/section-tabs";

/**
 * Instagram (D5c): one sidebar item while the native engine is on, its pages are tabs.
 * Every role reads; the API decides writes. With the flag off the pages say they are not
 * available, so no tabs are drawn.
 */
export default function InstagramLayout({ children }: { children: ReactNode }) {
  const params = useParams<{ tenant: string }>();
  const flag = useMetaNative();
  const base = `/app/${params.tenant}/instagram`;
  return (
    <>
      {flag.enabled && (
        <SectionTabs
          label="Instagram section"
          testId="ig-client-tabs"
          channel={{ key: "instagram", name: "Instagram" }}
          tabs={[
            { href: `${base}/accounts`, label: "Accounts" },
            { href: `${base}/automations`, label: "Automations" },
          ]}
        />
      )}
      {children}
    </>
  );
}
