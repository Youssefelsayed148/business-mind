"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";

import * as api from "@/lib/api";
import { SIGNUP } from "@/lib/onboarding-copy";
import { PasswordField } from "@/lib/password-field";
import { useSession } from "@/lib/session";
import { AuthBrand } from "@/lib/auth-brand";
import { Button, Field, Loading, Notice } from "@/lib/ui";
import "@/app/auth-screen.css";

/**
 * Self-service sign-up (W1.3). ADR-021 closed registration, ADR-025 reopens it behind the
 * server flag `self_serve_signup`: while the API reports it off, this page sends visitors to
 * /login exactly as before (a same-origin relative `next` is kept).
 */
function RegisterForm() {
  const router = useRouter();
  const params = useSearchParams();
  const { refresh } = useSession();
  const [open, setOpen] = useState<boolean | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [org, setOrg] = useState("");
  // A6 honeypot: hidden from people and screen readers; only automation fills it.
  const [website, setWebsite] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const raw = params.get("next") ?? "";
  const safeNext =
    raw.startsWith("/") && !raw.startsWith("//") && !raw.includes("\\")
      ? raw
      : null;
  const loginHref = safeNext
    ? `/login?next=${encodeURIComponent(safeNext)}`
    : "/login";

  useEffect(() => {
    void api
      .authConfig()
      .then((config) => {
        if (config.self_serve_signup) setOpen(true);
        else router.replace(loginHref);
      })
      .catch(() => router.replace(loginHref));
  }, [router, loginHref]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!email.trim() || !password) {
      setError(SIGNUP.missing);
      return;
    }
    setBusy(true);
    try {
      await api.register(email.trim(), password, undefined, website);
      // Provisioning creates the organization and its first bot in one step (D11).
      if (org.trim()) await api.selfServiceSignup(org.trim(), "Assistant");
      await refresh();
      router.push(safeNext ?? "/app");
    } catch (caught) {
      const code = (caught as { code?: string }).code;
      setError(
        code === "EMAIL_TAKEN"
          ? SIGNUP.taken
          : code === "RATE_LIMITED" || code === "SIGNUP_BUSY"
            ? SIGNUP.busy
            : code === "DISPOSABLE_EMAIL"
              ? SIGNUP.disposable
              : code === "WEAK_PASSWORD"
                ? SIGNUP.weakPassword
                : SIGNUP.generic,
      );
    } finally {
      setBusy(false);
    }
  }

  if (!open) return <Loading />;
  return (
    <main className="auth-page" data-testid="register-page">
      <AuthBrand />
      <h1>{SIGNUP.title}</h1>
      <p className="page-purpose">{SIGNUP.purpose}</p>
      <form onSubmit={onSubmit} noValidate>
        <Field label={SIGNUP.email}>
          {(control) => (
            <input
              {...control}
              type="email"
              name="email"
              autoComplete="email"
              dir="ltr"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          )}
        </Field>
        <Field label={SIGNUP.password}>
          {(control) => (
            <PasswordField
              {...control}
              name="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Field label="Organization name">
          {(control) => (
            <input
              {...control}
              type="text"
              name="organization"
              autoComplete="organization"
              value={org}
              onChange={(e) => setOrg(e.target.value)}
            />
          )}
        </Field>
        <div className="signup-hp" aria-hidden="true">
          <label>
            Website
            <input
              type="text"
              name="website"
              tabIndex={-1}
              autoComplete="off"
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
            />
          </label>
        </div>
        {error && <Notice message={error} tone="error" scope="item" />}
        <Button type="submit" disabled={busy}>
          {busy ? SIGNUP.submitting : SIGNUP.submit}
        </Button>
      </form>
      <p className="auth-footer">
        {SIGNUP.haveAccount} <Link href={loginHref}>{SIGNUP.signIn}</Link>
      </p>
    </main>
  );
}

export default function RegisterPage() {
  return (
    <Suspense fallback={<Loading />}>
      <RegisterForm />
    </Suspense>
  );
}
