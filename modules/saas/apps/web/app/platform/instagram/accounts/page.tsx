"use client";

import { NativeStaffInstagramAccounts } from "@/lib/meta/components";

/**
 * Instagram accounts of an organization, for staff (D5c, native). D8: the Many proxy page is
 * gone; with META_NATIVE_ENABLED off the native view shows its not-available state.
 */
export default function InstagramAccountsPage() {
  return <NativeStaffInstagramAccounts />;
}
