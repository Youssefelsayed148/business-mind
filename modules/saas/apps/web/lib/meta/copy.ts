/**
 * Every user-facing string of the native Meta screens, in one key map (plan section 5b).
 * Components read from here; nothing in lib/meta hard-codes copy.
 */
import type {
  MetaAccountStatus,
  MetaDeliveryStatus,
  MetaFailure,
  MetaPlatform,
} from "./types";

export const META_COPY = {
  platform: {
    whatsapp: "WhatsApp",
    facebook: "Facebook",
    instagram: "Instagram",
  } satisfies Record<MetaPlatform, string>,
  accountStatus: {
    connected: "Connected",
    needs_reauth: "Needs reconnecting",
    disconnected: "Disconnected",
  } satisfies Record<MetaAccountStatus, string>,
  deliveryStatus: {
    queued: "Queued",
    sent: "Sent",
    delivered: "Delivered",
    read: "Read",
    failed: "Not delivered",
  } satisfies Record<MetaDeliveryStatus, string>,
  failure: {
    forbidden: "Your role cannot open this page.",
    not_available: "This page is not available yet.",
    session: "Your session has ended. Sign in again.",
    unavailable: "The channel service is not available right now. Try again.",
    error: "Something went wrong. Try again.",
  } satisfies Record<MetaFailure, string>,
  connect: {
    idle: (platform: string) => `Connect ${platform}`,
    busy: (platform: string) => `Connecting ${platform}...`,
    failed: (platform: string) =>
      `${platform} could not be connected. Try again.`,
    forbidden: "Only an admin can connect channels.",
    /** Refusals worth naming instead of "try again"; `thing` is "Facebook Page" etc. */
    reasons: {
      QUOTA_EXCEEDED: (thing: string) =>
        `Your plan's ${thing} limit is reached. Select only one in Meta's popup, or disconnect the connected one first.`,
      BOT_REQUIRED: () => "Create a bot first, then connect the channel.",
      ASSET_ALREADY_CONNECTED: (thing: string) =>
        `This ${thing} is already connected to another organization.`,
    } as Record<string, (thing: string) => string>,
    thing: {
      facebook: "Facebook Page",
      instagram: "Instagram account",
      whatsapp: "WhatsApp number",
    } as Record<string, string>,
  },
  account: {
    externalId: "ID",
    listLabel: (platform: string) => `${platform} accounts`,
  },
  states: {
    loading: "Loading channels...",
    empty: "No channel is connected yet.",
    emptyPlatform: (platform: string) => `No ${platform} account is connected yet.`,
    retry: "Try again",
    goBack: "Go back",
    signIn: "Sign in",
  },
  facebook: {
    title: "Facebook Pages",
    purpose:
      "Messenger conversations of your connected Pages land in the inbox; the bot answers within Meta's 24-hour window.",
    pagesPurpose:
      "The Pages connected to this organization. Admins connect, pause the bot or disconnect a Page here.",
    connected: (count: number) =>
      count === 1 ? "1 Page connected." : `${count} Pages connected.`,
    conflicts: (names: string) =>
      `Already connected to another organization: ${names}.`,
    aiLabel: "Bot answers",
    aiHint: "Off: messages still reach the inbox for your team.",
    aiFailed: "The bot setting could not be saved. Try again.",
    disconnect: "Disconnect",
    disconnectTitle: (name: string) => `Disconnect ${name}?`,
    disconnectBody:
      "The Page stops receiving and sending messages here. You can connect it again later.",
    disconnected: "Facebook Page disconnected.",
    hardDelete: "Delete permanently",
    hardDeleteTitle: (name: string) => `Delete ${name} permanently?`,
    hardDeleteBody:
      "This permanently deletes the Page, its conversations and its token. This cannot be undone.",
    deleted: "Facebook Page permanently deleted.",
    actionFailed: "The Page could not be changed. Try again.",
    readOnly: "Read only",
  },
  whatsappCampaigns: {
    title: "WhatsApp campaigns",
    purpose:
      "Send an approved template to your contacts in paced batches and follow delivery as it happens.",
    newCampaign: "New campaign",
    loading: "Loading campaigns...",
    empty:
      "No campaigns yet. Create one, run a dry run to see who would receive it, then start it.",
    noNumber:
      "No WhatsApp number is connected. Connect a number on the Channels page first.",
    openChannels: "Open Channels",
    columns: {
      name: "Campaign",
      number: "Number",
      template: "Template",
      status: "Status",
      progress: "Progress",
      created: "Created",
    },
    progress: (sent: number, total: number, failed: number, skipped: number) =>
      `${sent} of ${total} sent · ${failed} failed · ${skipped} skipped`,
    back: "All campaigns",
    created: (when: string) => `Created ${when}`,
    liveRefresh: "Numbers refresh every 5 seconds while the campaign runs.",
    templateLine: (name: string, language: string) => `${name} (${language})`,
    templateStatus: "Template",
    templateNotApproved:
      "The template is not approved by Meta yet. Its status is checked with Meta every hour; start is possible once it is approved.",
    metrics: {
      recipients: "Recipients",
      sent: "Sent",
      delivered: "Delivered",
      read: "Read",
      failed: "Failed",
      skipped: "Skipped",
    },
    statusDetail: "Recipient status",
    statusDetailEmpty:
      "The audience is fixed when the campaign starts. Run a dry run to preview it.",
    reasons: "Failure and skip reasons",
    unknownOutcome:
      "An unknown outcome means Meta may have received the message but no answer came back. It is never retried, so nobody gets the message twice.",
    paused: {
      operator: "Paused by a team member.",
      circuit_breaker:
        "Paused automatically: too many recent sends failed. Check the reasons below before resuming.",
      account_health:
        "Paused automatically: the number's health needs attention. Refresh its health before resuming.",
    } as Record<string, string>,
    pausedOther: (reason: string) => `Paused: ${reason}.`,
    controls: "Campaign controls",
    controlsHint:
      "Cancel stops future sends; recipients not yet sent stay in the list for the record.",
    dryRun: "Dry run",
    dryRunBusy: "Checking...",
    dryRunTitle: "Dry run result",
    dryRunEligible: "Would receive it now",
    dryRunSkipped: "Will never receive it",
    dryRunBlocked: "Waiting on a temporary block",
    dryRunDays: "Estimated days to finish",
    dryRunCap: (used: number, cap: number) =>
      `${used} of ${cap} daily messages used in the last 24 hours.`,
    start: "Start campaign",
    startQueued: "Campaign queued. Sending starts in a moment.",
    pause: "Pause",
    pausedDone: "Campaign paused.",
    resume: "Resume",
    resumeNote: "Resume note",
    resumeNoteHint: "Required. Saved to the audit log with your name.",
    resumeNotePlaceholder: "Why is it safe to resume?",
    resumedDone: "Campaign resumed.",
    cancel: "Cancel campaign",
    cancelTitle: "Cancel this campaign?",
    cancelBody:
      "Future sends stop. Recipients not yet sent stay in the list for the record.",
    cancelledDone: "Campaign cancelled.",
    actionFailed: "The campaign could not be changed. Try again.",
    form: {
      title: "New WhatsApp campaign",
      purpose:
        "Name the campaign, pick the number and the Meta-approved template, and fill its variables.",
      number: "Number",
      name: "Campaign name",
      template: "Template name",
      templateHint:
        "Exactly as approved in Meta: lowercase letters, digits and underscores.",
      language: "Template language",
      languageHint: "The language code of the approved template, e.g. en_US.",
      throttle: "Messages per minute",
      throttleHint: "Sending pace for this campaign (1 to 1000).",
      schedule: "Start at (optional)",
      scheduleHint: "Leave empty to start it yourself after the dry run.",
      variables: "Template variables",
      variablesHint:
        "One row per placeholder in the template text: {{1}}, {{2}} and so on.",
      variable: (index: number) => `Variable {{${index}}}`,
      sourceLiteral: "Fixed text",
      sourceContact: "Contact name",
      value: "Text",
      fallback: "If the name is unknown",
      addVariable: "Add variable",
      removeVariable: "Remove",
      submit: "Create campaign",
      submitBusy: "Creating...",
      cancel: "Cancel",
      failed: "The campaign could not be created. Check the fields and try again.",
    },
    reason: {
      contact_opted_out: "Opted out",
      marketing_consent_required: "No marketing permission",
      transactional_attestation_required: "Utility attestation missing",
      invalid_wa_id: "Invalid WhatsApp number",
      account_mismatch: "Contact belongs to another number",
      template_not_approved: "Template is not approved",
      template_paused: "Template is paused by Meta",
      template_category_unsupported: "Template category cannot be sent",
      already_sent_in_campaign: "Already sent in this campaign",
      variable_unresolved: "A template variable could not be filled",
      outreach_disabled: "Outreach is switched off",
      outreach_paused: "Outreach is paused",
      health_unknown: "Number health not checked yet",
      health_stale: "Number health check is out of date",
      quality_red: "Number quality is red",
      account_disconnected: "Number is disconnected",
      daily_cap_reached: "Daily cap reached, queued for later",
      campaign_not_running: "Campaign is not running",
      outcome_unknown: "Outcome unknown (never retried)",
      recipient_unreachable: "Recipient unreachable",
      rate_limited: "Meta rate limit",
      access_token_missing: "Number needs reconnecting",
      send_failed: "Send failed",
      pending: "Waiting",
      sending: "Sending",
      sent: "Sent",
      delivered: "Delivered",
      read: "Read",
      failed: "Failed",
      skipped_not_eligible: "Skipped",
    } as Record<string, string>,
    status: {
      draft: "Draft",
      scheduled: "Scheduled",
      running: "Running",
      paused: "Paused",
      completed: "Completed",
      cancelled: "Cancelled",
      failed: "Failed",
    } as Record<string, string>,
    templateStatusLabel: {
      unknown: "Checking with Meta",
      pending: "Pending review",
      approved: "Approved",
      rejected: "Rejected",
      paused: "Paused by Meta",
      disabled: "Disabled by Meta",
      missing: "Not found in Meta",
    } as Record<string, string>,
  },
  whatsappHealth: {
    title: "WhatsApp health",
    purpose:
      "Quality, sending capacity and safety settings of each number. Health is checked with Meta every 15 minutes.",
    loading: "Loading number health...",
    empty:
      "No WhatsApp number is connected. Connect a number on the Channels page first.",
    quality: "Quality rating",
    tier: "Messaging tier",
    sentToday: "Sent in 24 h / daily cap",
    freshness: "Last health check",
    never: "Never checked",
    age: {
      now: "Just now",
      minutes: (n: number) => `${n} min ago`,
      hours: (n: number) => `${n} h ago`,
      days: (n: number) => `${n} days ago`,
    },
    notAvailable: "Not available",
    ready: "Ready for campaigns",
    blocked: (reason: string) => `Campaigns blocked: ${reason}`,
    pausedTitle: "Outreach paused",
    pausedReason: (reason: string) => `Reason: ${reason}`,
    pausedHint:
      "Resume a paused campaign once a fresh health check is green; outreach then opens again.",
    refresh: "Refresh from Meta",
    refreshBusy: "Requesting...",
    refreshQueued:
      "Health check requested. The stored result updates in a few seconds.",
    refreshFailed: "The health check could not be requested. Try again.",
    settings: "Outreach settings",
    ctwa: "Click-to-WhatsApp counts as consent",
    ctwaHint:
      "Only if your ad clearly says people agree to marketing messages. Counts for 72 hours after they write.",
    utility: "Utility templates are strictly transactional",
    utilityHint:
      "You confirm utility templates carry no marketing, so contacts without a marketing answer may receive them.",
    cap: "Daily outreach cap",
    capHint: "Most people messaged by campaigns in a rolling 24 hours.",
    save: "Save settings",
    saveBusy: "Saving...",
    saved: "Outreach settings saved.",
    saveFailed: "The settings could not be saved. Try again.",
  },
  instagram: {
    title: "Instagram accounts",
    purpose:
      "Instagram direct messages of your connected accounts land in the inbox; the bot answers within Meta's 24-hour window.",
    accountsPurpose:
      "The Instagram accounts connected to this organization. Admins connect, pause the bot, reconnect or disconnect an account here.",
    detailPurpose:
      "Connection health, the bot switch and the recent posts of this Instagram account.",
    loginLabel: "Login",
    login: {
      unified: "Facebook Login for Business",
      instagram: "Instagram Login",
    } as Record<string, string>,
    loginHint:
      "Facebook Login for Business connects accounts linked to a Facebook Page; Instagram Login connects a professional account on its own.",
    connectWith: (login: string) => `Connect with ${login}`,
    redirecting: "Opening Instagram...",
    connected: (count: number) =>
      count === 1
        ? "1 Instagram account connected."
        : `${count} Instagram accounts connected.`,
    conflicts: (names: string) =>
      `Already connected to another organization: ${names}.`,
    aiLabel: "Bot answers",
    aiHint: "Off: messages still reach the inbox for your team.",
    reconnect: "Reconnect",
    reconnectHint:
      "Log in again with the same Instagram account to renew its access.",
    disconnect: "Disconnect",
    disconnectTitle: (name: string) => `Disconnect ${name}?`,
    disconnectBody:
      "The account stops receiving and sending messages here and its token is removed. You can reconnect it later.",
    disconnected: "Instagram account disconnected.",
    hardDelete: "Delete permanently",
    hardDeleteTitle: (name: string) => `Delete ${name} permanently?`,
    hardDeleteBody:
      "This permanently deletes the account, its conversations and its token. This cannot be undone.",
    deleted: "Instagram account permanently deleted.",
    actionFailed: "The account could not be changed. Try again.",
    readOnly: "Read only",
    open: "Details",
    back: "All Instagram accounts",
    health: {
      healthy: "Healthy",
      degraded: "Needs attention",
      unhealthy: "Not working",
    } as Record<string, string>,
    healthLabel: "Health",
    degradedNote:
      "Renewing this account's access failed. It still works for now; reconnect it before the token expires.",
    needsReauthNote:
      "This account's access expired or was revoked. Reconnect it to receive and send messages again.",
    disconnectedNote:
      "This account is disconnected. Reconnect it to receive and send messages again.",
    tokenExpires: "Access expires",
    tokenNoExpiry: "Does not expire",
    connectedSince: "Connected since",
    media: "Recent posts",
    mediaEmpty: "No posts found on this account.",
    mediaMore: "Load more posts",
    mediaLoading: "Loading posts...",
    mediaReconnect: "Reconnect this account to see its posts.",
    mediaFailed: "Posts could not be loaded from Instagram. Try again.",
    mediaOpen: "Open on Instagram",
    callback: {
      title: "Connecting Instagram",
      working: "Finishing the Instagram connection...",
      done: "Instagram connected",
      failed: "Instagram was not connected",
      cancelled:
        "The Instagram login was cancelled or refused. Nothing was connected.",
      missing:
        "This page needs the answer from Instagram. Start the connection again from Channels.",
      unknown:
        "This connection was started in another browser tab or has expired. Start it again from Channels.",
      back: "Back to Instagram accounts",
      channels: "Go to your workspaces",
      choose: "Choose an Instagram account",
      chooseHelp:
        "This login shared more accounts than your plan allows. Pick the one to connect. Instagram asks you to continue once more. To replace a connected account, disconnect it first.",
      chooseOne: (name: string) => `Connect ${name}`,
    },
    errors: {
      ACCOUNT_NOT_SHARED:
        "This login did not share the account you chose. Start again and keep it selected.",
      RECONNECT_MISMATCH:
        "This login does not cover the account you are reconnecting. Log in with that same Instagram account.",
      INVALID_STATE:
        "This connection has expired or was already used. Start it again.",
      NO_ACCOUNTS_GRANTED:
        "No Instagram account was shared in this login. Start again and select at least one account.",
      ASSET_ALREADY_CONNECTED:
        "This Instagram account is already connected to another organization.",
      BOT_REQUIRED: "Create a bot before connecting Instagram.",
      QUOTA_EXCEEDED:
        "Your plan's Instagram account limit is reached. Disconnect the connected one first.",
      TOO_MANY_ACCOUNTS_SHARED:
        "This login shared more Instagram accounts than your plan allows. Start again and select only the account you want to connect. To replace a connected account, disconnect it first.",
      INSTAGRAM_LOGIN_NOT_CONFIGURED:
        "Instagram login is not set up on this server yet.",
      META_CONNECT_FAILED:
        "Instagram did not accept the connection. Try again in a moment.",
      META_GRANT_INVALID:
        "Instagram's answer could not be verified. Try again.",
      PLAN_LOCKED: "Your plan does not include Meta channels.",
      PAYMENT_REQUIRED:
        "This organization needs a payment before channels can be connected.",
    } as Record<string, string>,
  },
  instagramAutomation: {
    delivery: "Delivery",
    deliveryPurpose:
      "How the private message reaches the commenter, and whether the comment gets a public reply.",
    deliveryMode: "Delivery",
    mode: {
      instant: "Send the message at once",
      follow_prompt: "Ask them to follow first",
    } as Record<string, string>,
    modeHint:
      "Follow first: the commenter gets a card with your profile link and a button; the message is sent once they follow. People Instagram already confirms as followers get the message at once.",
    followTitle: "Card title",
    followDescription: "Card text",
    followProfileUrl: "Your profile link",
    followLimit: "Up to 80 characters.",
    followButtonLabel: "Confirm button text",
    followButtonHint:
      "Up to 20 characters. Write it in your customers' language, for example Arabic.",
    followProfileLabel: "Profile button text",
    followProfileHint: "For example https://instagram.com/youraccount",
    followRequired:
      "The card needs a title, text and profile link before the automation can be turned on.",
    commentReply: "Reply publicly to the comment",
    commentReplyText: "Public reply",
    commentReplyHint: "A short public answer under the comment, for example: Sent you a DM!",
    post: "Post",
    postAny: "Any post",
    postSpecific: "One post",
    postChoose: "Choose a post",
    postNone: "No post chosen yet.",
    save: "Save delivery",
    saving: "Saving...",
    saved: "Delivery settings saved.",
    comments: "Received comments",
    commentsEmpty: "No comments received yet.",
  },
  /** Outcome of one received comment (channel_comments.status). */
  commentStatus: {
    received: "Received",
    no_match: "No keyword matched",
    queued: "Queued",
    sending: "Sending",
    sent: "Message sent",
    prompt_sent: "Follow card sent, waiting for a follow",
    failed: "Failed",
    expired: "Expired",
    cooldown: "In cooldown",
    skipped: "Skipped",
  } as Record<string, string>,
  /** Native WhatsApp numbers on the Channels page (Phase C, A2 findings 2 and 3). */
  whatsappNumbers: {
    title: "WhatsApp numbers",
    purpose:
      "Inbound WhatsApp messages land in the inbox; the bot answers within Meta's 24-hour customer service window.",
    health: (value: string) => `Number health: ${value}`,
    healthLink: "Number health",
    aiLabel: "Bot answers",
    aiHint: "Off: messages still reach the inbox for your team.",
    disconnect: "Disconnect",
    disconnectTitle: (name: string) => `Disconnect ${name}?`,
    disconnectBody:
      "The number stops receiving and sending messages here. Connect it again with WhatsApp signup later.",
    disconnected: "WhatsApp number disconnected.",
    hardDelete: "Delete permanently",
    hardDeleteTitle: (name: string) => `Delete ${name} permanently?`,
    hardDeleteBody:
      "This permanently deletes the number, its conversations, consent records and token. This cannot be undone.",
    deleted: "WhatsApp number permanently deleted.",
    actionFailed: "The number could not be changed. Try again.",
    readOnly: "Read only",
    connectHint:
      "Connect opens Meta's WhatsApp signup in a popup: choose or create your WhatsApp Business account and verify the number there.",
    connected: (name: string) => `${name} connected.`,
    cancelled: "WhatsApp signup was closed before it finished. Nothing was connected.",
    noDetails:
      "WhatsApp signup did not send the number details. Nothing was connected. Try again.",
    sdkFailed: "Could not open WhatsApp signup. Check your connection and try again.",
  },
} as const;
