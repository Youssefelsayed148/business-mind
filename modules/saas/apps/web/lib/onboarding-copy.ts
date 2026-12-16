/** All W1 wizard and verification text in one place (ready for translation). */
import type { SetupLock, SetupStepKey } from "./api";

export const STEP_TEXT: Record<
  SetupStepKey,
  { title: string; body: string; href: (tenant: string) => string; cta: string }
> = {
  profile: {
    title: "Name your organization",
    body: "Check your organization name. You can change it any time in settings.",
    href: (t) => `/app/${t}/settings`,
    cta: "Open settings",
  },
  channels: {
    title: "Connect your channels",
    body: "Connect WhatsApp, Facebook and Instagram so customers can reach your bot.",
    href: (t) => `/app/${t}/channels`,
    cta: "Open channels",
  },
  documents: {
    title: "Add your documents",
    body: "Give your bot the pages and files it should answer from.",
    href: (t) => `/app/${t}/bots`,
    cta: "Open bots",
  },
  bot: {
    title: "Create your bot",
    body: "Set up the assistant that talks to your customers.",
    href: (t) => `/app/${t}/bots`,
    cta: "Open bots",
  },
  test: {
    title: "Test your bot",
    body: "Ask your bot a few questions before customers do.",
    href: (t) => `/app/${t}/bots`,
    cta: "Open bots",
  },
};

export const LOCK_TEXT: Record<SetupLock, string> = {
  workspace_pending:
    "Your messaging workspace is being prepared by our team. This step opens when it is ready.",
  not_available_yet: "This step is not available yet. It is coming soon.",
  email_unverified: "Confirm your email address to unlock this step.",
};

export const SETUP = {
  title: "Set up your workspace",
  purpose: "A few steps to get your assistant ready for customers.",
  progress: (done: number, total: number) => `${done} of ${total} steps done`,
  done: "Done",
  waiting: "Waiting on our team",
  skipped: "Skipped",
  skip: "Skip for now",
  unskip: "Undo skip",
  dismiss: "Hide this guide",
  reopen: "Show the setup guide",
  complete: "Your workspace is set up.",
  loadError: "We could not load the setup guide.",
};

export const VERIFY = {
  bannerTitle: "Confirm your email address",
  banner: "We sent a link to your email. Open it to unlock all features.",
  resend: "Send the link again",
  resent: "If your address is not confirmed yet, a new link is on its way.",
  tooSoon: "Please wait a minute before asking again.",
  verifying: "Confirming your email address…",
  success: "Your email address is confirmed.",
  failure: "This link is invalid or has expired. Sign in and ask for a new one.",
  missing: "This link is incomplete.",
  continue: "Continue",
};

export const SIGNUP = {
  title: "Create your account",
  purpose: "Start free. Create your account, then set up your organization.",
  email: "Email",
  password: "Password",
  submit: "Create account",
  submitting: "Creating account…",
  haveAccount: "Already have an account?",
  signIn: "Sign in",
  missing: "Enter your email address and a password.",
  taken: "An account with this email already exists. Try signing in.",
  busy: "Too many sign-ups right now. Please try again in a while.",
  disposable: "Please use a permanent email address.",
  weakPassword: "Choose a less common password that is not your email address.",
  generic: "We could not create your account. Try again.",
};
