"use client";

import { useState } from "react";

import * as api from "@/lib/api";
import { VERIFY } from "@/lib/onboarding-copy";
import { Button } from "@/lib/ui";
import { useSession } from "@/lib/session";
import "@/app/onboarding-screen.css";

/** Shown only while the API says the signed-in user has not confirmed their email (W1.2). */
export function VerifyBanner() {
  const { me } = useSession();
  const [note, setNote] = useState<string | null>(null);
  if (!me || me.email_verified !== false) return null;
  async function resend() {
    try {
      await api.resendVerification();
      setNote(VERIFY.resent);
    } catch (caught) {
      setNote(
        (caught as { status?: number }).status === 429
          ? VERIFY.tooSoon
          : VERIFY.resent,
      );
    }
  }
  return (
    <div className="verify-banner" role="status" data-testid="verify-banner">
      <div>
        <strong>{VERIFY.bannerTitle}</strong>
        <span>{note ?? VERIFY.banner}</span>
      </div>
      <Button variant="quiet" onClick={resend}>
        {VERIFY.resend}
      </Button>
    </div>
  );
}
