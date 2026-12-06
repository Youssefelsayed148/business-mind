"use client";

import { useParams } from "next/navigation";
import type { ReactNode } from "react";

import { SectionTabs } from "@/lib/section-tabs";

/** Facebook: one sidebar item, its pages are tabs. Every role reads; the API decides writes. */
export default function FacebookLayout({ children }: { children: ReactNode }) {
  const params = useParams<{ tenant: string }>();
  const base = `/app/${params.tenant}/facebook`;
  return (
    <>
      <SectionTabs
        label="Facebook section"
        testId="fb-tabs"
        channel={{ key: "messenger", name: "Facebook" }}
        tabs={[
          { href: `${base}/campaigns`, label: "Campaigns" },
          { href: `${base}/pages`, label: "Pages" },
        ]}
      />
      {children}
    </>
  );
}
