import {
  DELETION_DEADLINE_DAYS,
  LEGAL_ENTITY,
  API_PUBLIC_BASE,
  PRIVACY_EMAIL,
} from "@/lib/legal-contact";

/**
 * Public data-deletion instructions page (the URL Meta asks for under App settings, Basic).
 * Facts here follow docs/data-deletion-runbook.md: a callback or an email request starts the
 * process, an operator verifies identity and finishes it, and a receipt is never proof of
 * completed erasure, so the page says "we aim to" and never promises instant deletion.
 */
export default function DataDeletionPage() {
  return (
    <main style={{ maxWidth: 800, margin: "0 auto", padding: "48px 24px" }}>
      <h1>Data deletion</h1>
      <p>
        {LEGAL_ENTITY} operates Business Mind. You can ask us to delete the data
        Business Mind holds about you. There are two ways to start.
      </p>
      <h2>Option A: remove Business Mind from Facebook or Instagram</h2>
      <ol>
        <li>
          Open your Facebook or Instagram settings and go to Apps and Websites.
        </li>
        <li>Find Business Mind, select it and choose Remove.</li>
        <li>
          Meta tells Business Mind that the app was removed. We then disconnect
          the channel, turn off AI and automation for it, and delete the access
          tokens we stored for it. Removing the app does not by itself erase
          conversation history. For that, use option B.
        </li>
      </ol>
      <h2>Option B: ask us by email</h2>
      <ol>
        <li>
          Write to {PRIVACY_EMAIL} with the subject &quot;Data deletion
          request&quot;.
        </li>
        <li>
          Tell us the business or workspace, the channel (Facebook, Instagram,
          WhatsApp or website chat) and the name, phone number or account handle
          you used. Do not send passwords or access tokens.
        </li>
        <li>
          We may ask you to prove that you own the account before we delete
          anything, to protect you from fraudulent requests.
        </li>
        <li>
          We reply with a confirmation code. If the conversation belongs to a
          business using Business Mind, we may also pass your request to that
          business.
        </li>
        <li>
          We aim to complete the request within {DELETION_DEADLINE_DAYS} days
          and tell you when it is done.
        </li>
      </ol>
      <h2>What is deleted</h2>
      <p>
        Stored access tokens and channel connection data, and the contact
        records and messages we hold for your request. Some records may be kept
        where the law requires, or for security and fraud prevention. Backups are
        overwritten on their normal recovery schedule, so deletion from backups
        is not instant.
      </p>
      <h2>Check the status</h2>
      <p>
        If you have a confirmation code, the status page is{" "}
        <span className="wrap-anywhere">{`${API_PUBLIC_BASE}/api/meta/compliance/status/<confirmation code>`}</span>. It
        shows only whether the request is pending or completed, with no personal
        details.
      </p>
      <h2>Questions</h2>
      <p>Write to {PRIVACY_EMAIL}.</p>
    </main>
  );
}
