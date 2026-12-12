"use client";

import { NativeStaffMessages } from "@/lib/meta/components";

/**
 * Outbound channel messages and retry (D4b, native). D8: the Many proxy page is gone; with
 * META_NATIVE_ENABLED off the native view shows its not-available state.
 */
export default function StaffMessagesPage() {
  return <NativeStaffMessages />;
}
