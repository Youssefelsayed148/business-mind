"use client";

import { NativeChannelsOverview } from "@/lib/meta/components";

import "@/app/overview-screen.css";

/**
 * Channels overview for staff: today's activity across organizations (D4b, native). D8: moved
 * here from `/platform/many` when the Many proxy page was removed; with META_NATIVE_ENABLED off
 * the native view shows its not-available state.
 */
export default function ChannelsOverviewPage() {
  return <NativeChannelsOverview />;
}
