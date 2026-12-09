"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import * as api from "@/lib/api";
import { VERIFY } from "@/lib/onboarding-copy";
import { AuthBrand } from "@/lib/auth-brand";
import { Loading, Notice } from "@/lib/ui";
import "@/app/auth-screen.css";

type Phase = "working" | "ok" | "bad" | "missing";

/** Opening the link only shows this page; the token is spent by the POST below (never by GET). */
function VerifyEmail() {
  const token = useSearchParams().get("token");
  const [phase, setPhase] = useState<Phase>(token ? "working" : "missing");

  useEffect(() => {
    if (!token) return;
    let live = true;
    void api
      .verifyEmail(token)
      .then(() => live && setPhase("ok"))
      .catch(() => live && setPhase("bad"));
    return () => {
      live = false;
    };
  }, [token]);

  return (
    <main className="auth-page" data-testid="verify-email-page">
      <AuthBrand />
      <h1>{VERIFY.bannerTitle}</h1>
      {phase === "working" && <Loading label={VERIFY.verifying} />}
      {phase === "ok" && (
        <div data-testid="verify-ok">
          <Notice message={VERIFY.success} scope="item" />
          <p className="auth-footer">
            <Link href="/app">{VERIFY.continue}</Link>
          </p>
        </div>
      )}
      {(phase === "bad" || phase === "missing") && (
        <div data-testid="verify-bad">
          <Notice
            message={phase === "bad" ? VERIFY.failure : VERIFY.missing}
            tone="error"
            scope="item"
          />
          <p className="auth-footer">
            <Link href="/login">Back to sign in</Link>
          </p>
        </div>
      )}
    </main>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={<Loading />}>
      <VerifyEmail />
    </Suspense>
  );
}
