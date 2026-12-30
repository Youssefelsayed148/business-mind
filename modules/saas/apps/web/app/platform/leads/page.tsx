"use client";

import { NativeStaffLeads } from "@/lib/meta/components";

/**
 * Channel leads across organizations (D4b, native). D8: the Many proxy page is gone; with
 * META_NATIVE_ENABLED off the native view shows its not-available state.
 */
export default function StaffLeadsPage() {
  return <NativeStaffLeads />;
}
