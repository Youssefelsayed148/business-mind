"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { MessageCircle } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import { OsirisMark } from "@/components/brand/OsirisMark";
import { AsciiField } from "@/components/brand/AsciiField";
import { login, setAccessToken } from "@/lib/auth";
import { useToast } from "@/components/ToastProvider";

/* Notch cut from the panel's top-right corner, and the radius of its two concave joins. */
const NOTCH = 64;
const JOIN = 24;
// Both joins sit left of / below a top-right notch, so the white wedge is their top-right corner.
const joinStyle = { width: JOIN, height: JOIN, background: `radial-gradient(circle at 0% 100%, transparent ${JOIN - 0.5}px, rgb(var(--surface)) ${JOIN}px)` };

/* The animated bot, centred, typing and then sending its DM on a loop. */
function HeroScene() {
  return (
    <div className="relative flex h-full w-full items-center justify-center">
      {/* Halo behind the bot */}
      <div aria-hidden="true" className="hero-halo absolute h-[360px] w-[360px] rounded-full bg-[radial-gradient(circle,rgb(106_200_255/0.45),transparent_65%)]" />

      <div className="relative">
        <div className="hero-float relative">
          <OsirisMark bot tone="current" className="h-[128px] w-[128px] text-white xl:h-[144px] xl:w-[144px]" />
        </div>

        {/* 1. The bot is typing */}
        <div className="hero-chat hero-chat--typing absolute -right-[84px] top-[6px]">
          <div className="flex items-center gap-1 rounded-full bg-white px-3.5 py-2.5">
            <span className="typing-dot h-1.5 w-1.5 rounded-full bg-brand-600" />
            <span className="typing-dot h-1.5 w-1.5 rounded-full bg-brand-600" />
            <span className="typing-dot h-1.5 w-1.5 rounded-full bg-brand-600" />
          </div>
        </div>

        {/* 2. Then the DM card appears */}
        <div className="hero-chat hero-chat--reply absolute -right-[208px] top-[2px] w-[214px] xl:-right-[228px]">
          <div className="rounded-2xl rounded-bl-md bg-white p-3 text-ink">
            <p className="flex items-center gap-1.5 text-[11.5px] text-muted">
              <MessageCircle className="h-3 w-3 text-brand-600" aria-hidden="true" /> Sent as a DM · 0.8s
            </p>
            <p className="mt-1 text-[14px] font-medium">Hey Sara 👋 Here’s 30% off just for you: BF30</p>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const toast = useToast();

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const result = await login(email, password);
      setAccessToken(result.access_token);
      router.push("/overview");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Login failed";
      setError(message);
      toast.error(message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="grid min-h-screen bg-white lg:h-screen lg:grid-cols-2">
      {/* Left: brand panel, inset from the top, left and bottom like a framed card */}
      <section className="hidden py-1 pl-1 lg:block">
        {/* Top-right is square: an empty white notch is cut out of it, joined by two concave curves. */}
        <div className="relative h-full overflow-hidden rounded-[28px] rounded-tr-none bg-brand-600">
          <div aria-hidden="true" className="absolute -right-px -top-px z-20 bg-white" style={{ width: NOTCH + 1, height: NOTCH + 1, borderBottomLeftRadius: JOIN }} />
          <div aria-hidden="true" className="absolute top-0 z-20" style={{ right: NOTCH, ...joinStyle }} />
          <div aria-hidden="true" className="absolute right-0 z-20" style={{ top: NOTCH, ...joinStyle }} />
          {/* Atmosphere: deep-to-bright Osiris blue with a soft sky bloom and a faint drifting ASCII field */}
          <div aria-hidden="true" className="absolute inset-0 bg-[radial-gradient(120%_80%_at_30%_10%,#4F86FF_0%,#1F5EFF_38%,#0B2A9E_78%,#071A63_100%)]" />
          <AsciiField className="absolute inset-0 text-white/[0.13] [mask-image:radial-gradient(ellipse_at_50%_40%,black_25%,transparent_80%)]" />

          {/* Scene */}
          <div className="absolute inset-x-0 top-0 bottom-[150px]">
            <HeroScene />
          </div>

          {/* Heading, held off the edges like the reference frame */}
          <div className="absolute inset-x-8 bottom-8 xl:inset-x-10 xl:bottom-10">
            <h2 className="max-w-[520px] text-[32px] font-normal leading-[1.12] text-white xl:text-[36px]">
              Turn every comment into a <span className="bg-gradient-to-r from-white via-[#CDEBFF] to-[#6AC8FF] bg-clip-text text-transparent">conversation.</span>
            </h2>
          </div>
        </div>
      </section>

      {/* Right: the form */}
      <section className="flex items-center justify-center px-6 py-12">
        <form onSubmit={onSubmit} className="grid w-full max-w-[360px] gap-5 animate-fade-in">
          <div className="mb-3">
            <div className="mb-8 flex items-center gap-2 lg:hidden">
              <OsirisMark bot tone="current" className="h-8 w-8 text-brand-600" />
              <span className="text-[17px] font-semibold text-ink">Business Mind</span>
            </div>
            <p className="text-[13px] font-medium text-subtle">Admin workspace</p>
            <h1 className="mt-1.5 text-[30px] font-medium leading-tight text-ink">Sign in</h1>
          </div>
          <Field label="Email" type="email" autoComplete="email" placeholder="you@company.com" value={email} onChange={(event) => setEmail(event.target.value)} required />
          <Field label="Password" type="password" autoComplete="current-password" placeholder="••••••••" value={password} onChange={(event) => setPassword(event.target.value)} required />
          {error ? <p className="rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-[13px] text-red-700" role="alert">{error}</p> : null}
          <Button type="submit" size="lg" disabled={loading} className="mt-1 w-full">
            {loading ? "Signing in…" : "Continue"}
          </Button>
          <p className="border-t border-line pt-5 text-[12px] leading-5 text-muted">
            By signing in you agree to our{" "}
            <Link href="/terms" className="text-ink underline decoration-line-strong underline-offset-2 hover:decoration-ink">
              Terms of Service
            </Link>{" "}
            and{" "}
            <Link href="/privacy" className="text-ink underline decoration-line-strong underline-offset-2 hover:decoration-ink">
              Privacy Policy
            </Link>
            .
          </p>
        </form>
      </section>
    </main>
  );
}
