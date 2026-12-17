"use client";

import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";

import { cleanCode } from "@/lib/identity";
import { PasswordField } from "@/lib/password-field";
import * as api from "@/lib/api";
import { useSession } from "@/lib/session";
import { Button, Field, Notice } from "@/lib/ui";
import "@/app/auth-screen.css";
import { AsciiField } from "@/lib/ascii-field";
import { BotMark } from "@/lib/bot-mark";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { refresh } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // Two-step verification (identity v2): asked only after the API says a code is needed.
  const [needsCode, setNeedsCode] = useState(false);
  const [mfaCode, setMfaCode] = useState("");
  const [codeError, setCodeError] = useState<string | null>(null);
  const [identityV2, setIdentityV2] = useState(false);
  const [signupOpen, setSignupOpen] = useState(false);
  const next = searchParams.get("next") ?? "";

  // The session-expired redirect lands here with the original path preserved.
  const safeNext =
    next.startsWith("/") && !next.startsWith("//") && !next.includes("\\")
      ? next
      : null;
  const destination = safeNext ?? "/app";
  const registerHref = safeNext
    ? `/register?next=${encodeURIComponent(safeNext)}`
    : "/register";

  useEffect(() => {
    void api
      .authConfig()
      .then((config) => {
        setIdentityV2(config.identity_v2 === true);
        setSignupOpen(config.self_serve_signup === true);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    void api
      .me()
      .then((existing) => {
        if (existing) router.replace("/app");
      })
      // A signed-out visitor gets 401 here: stay on the form.
      .catch(() => undefined);
  }, [router]);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    const missingEmail = email.trim() ? null : "Enter your email address.";
    const missingPassword = password ? null : "Enter your password.";
    setEmailError(missingEmail);
    setPasswordError(missingPassword);
    if (missingEmail || missingPassword) return;
    const code = needsCode ? cleanCode(mfaCode) : null;
    if (needsCode && !code) {
      setCodeError("Enter the 6-digit code from your app, or a recovery code.");
      return;
    }
    setCodeError(null);
    setSubmitting(true);
    try {
      await api.login(email, password, code ?? undefined);
      await refresh(); // update the session context before navigating
      router.push(destination);
    } catch (caught) {
      const apiCode = (caught as { code?: string }).code;
      if (apiCode === "MFA_REQUIRED") {
        setNeedsCode(true);
        setError(null);
      } else if (apiCode === "INVALID_MFA_CODE") {
        setNeedsCode(true);
        setCodeError("That code is not correct. Try again.");
      } else {
        setError(caught instanceof Error ? caught.message : "Sign in failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-shell">
      {/* Brand panel: a framed card with a notch cut from its bottom-right corner. */}
      <section className="login-panel" aria-hidden="true">
        <div className="login-panel-card">
          <span className="panel-notch" />
          <span className="panel-join panel-join-left" />
          <span className="panel-join panel-join-top" />
          <AsciiField className="panel-ascii" />
          <div className="panel-scene">
            <div className="panel-halo" />
            <div className="panel-bot">
              <div className="panel-float">
                <BotMark size={132} tone="light" />
              </div>
            </div>
          </div>
          <h2 className="panel-title">
            Every customer conversation, <span>one smart workspace.</span>
          </h2>
        </div>
      </section>

      <section className="login-form-side">
        <form onSubmit={onSubmit} noValidate className="login-form">
          <div className="login-heading">
            <p className="login-eyebrow">Business Mind</p>
            <h1>Sign in</h1>
          </div>
          <Field label="Email" error={emailError}>
            {(control) => (
              <input
                {...control}
                type="email"
                name="email"
                autoComplete="email"
                placeholder="you@company.com"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            )}
          </Field>
          <Field label="Password" error={passwordError}>
            {(control) => (
              <PasswordField
                {...control}
                type="password"
                name="password"
                autoComplete="current-password"
                placeholder="••••••••"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            )}
          </Field>
          {needsCode && (
            <Field
              label="Verification code"
              hint="From your authenticator app, or one of your recovery codes."
              error={codeError ?? undefined}
            >
              {(control) => (
                <input
                  {...control}
                  type="text"
                  name="mfa-code"
                  autoComplete="one-time-code"
                  inputMode="text"
                  dir="ltr"
                  autoFocus
                  value={mfaCode}
                  onChange={(event) => setMfaCode(event.target.value)}
                />
              )}
            </Field>
          )}
          {error && <Notice message={error} tone="error" scope="item" />}
          <Button type="submit" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </Button>
          {identityV2 ? (
            <p className="login-help">
              <Link href="/forgot-password">Forgot your password?</Link>
            </p>
          ) : (
            <p className="login-help">
              Forgot your password? Contact your administrator.
            </p>
          )}
          {signupOpen && (
            <p className="login-help">
              New here? <Link href={registerHref}>Create an account</Link>
            </p>
          )}
          <p className="login-legal">
            By signing in you agree to our{" "}
            <Link href="/terms">Terms of use</Link> and{" "}
            <Link href="/privacy">Privacy policy</Link>.
          </p>
        </form>
      </section>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<main className="eyebrow">Loading…</main>}>
      <LoginForm />
    </Suspense>
  );
}
