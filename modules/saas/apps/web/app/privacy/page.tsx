import Link from "next/link";
import {
  LEGAL_ADDRESS,
  LEGAL_ENTITY,
  PRIVACY_EMAIL,
} from "@/lib/legal-contact";

export default function PrivacyPage() {
  return (
    <main style={{ maxWidth: 800, margin: "0 auto", padding: "48px 24px" }}>
      <h1>Privacy notice</h1>
      <p>Updated 19 December 2026</p>
      <h2>Who uses your information</h2>
      <p>
        The business whose chatbot you use determines why it collects your
        information and how its team uses it. {LEGAL_ENTITY} operates this SaaS
        to process conversations and customer records for that business. We also
        use account, security and operational records to run and protect the
        service. Contact the business through its published support channel for
        questions about your conversation or a request to access or erase it.
      </p>
      <h2>Information processed</h2>
      <p>
        Depending on what you share and the features the business enables, the
        service processes your messages, contact details, channel identifiers,
        conversation history, delivery states, handoff records and feedback.
        Business staff accounts and access records support administration and
        security. Please avoid sending passwords, payment card details or other
        information the business does not need.
      </p>
      <h2>Connected channels and AI services</h2>
      <p>
        A business may connect WhatsApp, Facebook Messenger or Instagram to
        Business Mind. Business Mind receives the messages and events that Meta
        sends for the connected account, stores the access tokens for it in
        encrypted form, and sends replies through Meta on the business&apos;s
        instructions.
      </p>
      <p>
        AI providers selected for the business may process the message and
        relevant business knowledge to generate a reply. AI answers can be
        inaccurate. The business can arrange a human handoff; the service is for
        that business&apos;s support, rather than a general-purpose assistant.
        Information is not used to train our own general-purpose AI model.
      </p>
      <h2>AI assistants connected by business staff</h2>
      <p>
        A member of a business&apos;s team may connect an AI assistant they
        choose, such as Claude or ChatGPT, to Business Mind, by signing in or
        with a personal access token. The assistant can then work with the
        organizations covered by that connection, within the person&apos;s role,
        the access level and the areas they selected. Depending on these, it can
        read and change organization details, bot settings, knowledge, channel
        accounts, automations, campaigns, templates, analytics and team
        membership.
      </p>
      <p>
        Conversations, contact records and follow-ups, which contain
        customers&apos; personal data, are given to an assistant only after the
        organization&apos;s Owner turns that area on and the person selects it
        for the connection. It is off until then. Sending messages, publishing,
        making a bot or automation live, starting campaigns, deleting,
        disconnecting and team changes are carried out only after a person
        approves them in Business Mind.
      </p>
      <p>
        Information the assistant receives is processed by that assistant&apos;s
        provider under the provider&apos;s own terms and privacy policy, which
        may involve processing in another country. We record who made each
        request, which connection and function were used, and the outcome, but
        not the content returned. We keep what an assistant asked to change, so
        that it can be shown for approval.
      </p>
      <p>
        An organization&apos;s Owner can turn AI access, or any area of it, off
        for their organization on the Account page. Connections end within 90
        days and can be revoked at any time. Turning access off or revoking a
        connection stops further requests; it does not remove information
        already received by the assistant or its provider.
      </p>
      <h2>Access, retention and erasure</h2>
      <p>
        Authorized business staff and platform operators access data according
        to their roles. Conversation retention follows the business&apos;s
        configured policy. Stored channel-event payloads are cleared at that
        cutoff; limited event identifiers may remain for at least 30 days to
        prevent duplicate processing. Limited usage-accounting records may
        remain without message content or a link to the erased contact. A
        narrowly scoped, pseudonymous record derived from the connection and
        customer identifier may remain after erasure to prevent delayed or
        replayed events recreating the erased record. It is retained until that
        connection or organization is deleted and is not a copy of the
        conversation.
      </p>
      <p>
        A deletion request covers the data this service holds about you.
        Disconnecting a channel alone does not erase its conversation history.
        The business or an authorized operator must complete erasure in this
        service. Operational backups follow the operator&apos;s recovery
        schedule; restored data must be subject to the same erasure
        instructions. We do not promise that disconnecting an account instantly
        removes data from backups.
      </p>
      <h2>Contact and deletion requests</h2>
      <p>
        {LEGAL_ENTITY}, {LEGAL_ADDRESS}, operates Business Mind. To ask about
        your information or to request deletion, write to {PRIVACY_EMAIL}. The
        steps, what is deleted and the time we aim for are on the data deletion
        page at /data-deletion.
      </p>
      <h2>Cookies and service providers</h2>
      <p>
        Necessary cookies support sign-in, request protection and widget
        sessions. Hosting, storage and configured AI services process data
        needed to provide the service. The business can request the applicable
        service-provider and hosting details from its operator. No specific
        storage country is promised by this notice.
      </p>
      <p>
        <Link href="/terms">Terms of use</Link>
      </p>
    </main>
  );
}
