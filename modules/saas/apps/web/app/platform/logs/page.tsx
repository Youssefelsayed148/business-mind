"use client";

import { NativeStaffLogs } from "@/lib/meta/components";

/**
 * Channel actions and failed webhook deliveries (D4b, native). D8: the Many proxy page is
 * gone; with META_NATIVE_ENABLED off the native view shows its not-available state.
 */
export default function StaffLogsPage() {
  return <NativeStaffLogs />;
}
