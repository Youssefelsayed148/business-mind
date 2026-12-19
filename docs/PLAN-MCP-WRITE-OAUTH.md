# Plan: assistants that can act (MCP stage 2) and ChatGPT / Claude sign-in (stage 3)

Written and approved by the owner 2026-12-19, with the recommended answer to each decision in section 7.
Read `PLAN-MCP-ACCESS.md` first (stage 1 is merged into `main`, not deployed).

## 1. Goal

A person connects ChatGPT or Claude and asks it to run their organizations: bots,
knowledge, channels, automations, campaigns, inbox, contacts and team. The person, and each
organization's Owner, stay in control of what it may do.

## 2. Control model

An action is allowed only when all of these allow it:

1. **The person's role** in that organization (the API's own checks, as today).
2. **The connection's level:** read, write (acts, reads names and IDs only) or owner (both).
3. **The connection's areas,** chosen on the consent screen: bots and knowledge, channels and
   automations, campaigns, inbox and contacts, team and organization.
4. **The organization Owner's switches:** AI access on or off (built), and each area on or off.
   Inbox and contacts start **off**, because they send customers' data to the AI provider.

**Approvals.** These are never carried out directly. The assistant prepares them and a person
approves in Business Mind, seeing exactly what will happen: sending a message to a customer,
starting or resuming a campaign, activating an automation, publishing knowledge, making a bot
live, deleting or disconnecting anything, and inviting, removing or changing the role of a
team member. An approval expires after 24 hours and runs with the approver's own permissions,
checked again at that moment. Inbox text is written by outsiders and can carry instructions
aimed at the assistant; approval is what stops those from having an effect.

**Never available to an assistant:** passwords and two-step sign-in, access tokens and
connections, the AI access switches, approving its own actions, billing and payments, and
platform staff functions. Finishing a Meta login is done by a person through a link.
Creating organizations stays out (one per client account, 2026-12-16).

**Visibility.** An "AI activity" page per organization (who, which assistant, what, result),
a list of connections with revoke, and an email when a new connection is made.

## 3. What clients can do today (checked in code, 2026-12-19)

| Action | Today, identity v2 on | Consequence |
|---|---|---|
| Upload and publish knowledge | Manager and above (`knowledge.write`, every location) | No change needed |
| Create, edit, archive a bot | Staff, or Owner/Admin **only with `CLIENT_OWNED_BOTS_ENABLED`** | Confirm the server value; the deploy report does not list it |
| Automations | `campaigns.manage` / `campaigns.run` | No change needed |
| Campaigns, templates, disconnect | Admin and above | No change needed |

`PLAN-MCP-ACCESS.md` says publishing is staff only. That holds only with identity v2 off.

## 4. Tools

| Area | Direct | Needs approval |
|---|---|---|
| Bots | `create_bot`, `update_bot`, `get_bot_readiness` | `make_bot_live`, `archive_bot` |
| Knowledge | `add_knowledge` (text or Q&A), `replace_knowledge`, `start_ingestion` | `publish_knowledge`, `delete_knowledge` |
| Channels | `get_connect_link`, `update_channel_ai_settings` | `disconnect_channel` |
| Automations | `create_automation`, `update_automation`, `simulate_automation`, `pause_automation` | `activate_automation`, `delete_automation` |
| Campaigns | `create_campaign_draft`, `update_campaign_draft`, `dry_run_campaign`, `pause_campaign`, template drafts | `start_campaign`, `resume_campaign`, `cancel_campaign`, template submit and test send |
| Inbox and contacts | `list_conversations`, `read_conversation`, `list_contacts`, `draft_reply`, notes and follow-ups | `send_reply`, `delete_contact`, `erase_customer` |
| Team and organization | `list_members`, `update_organization` | `invite_member`, `change_role`, `remove_member` |

The exact list per area is fixed when that step starts, against the routes then in `main`.
Actions with no route are reported, not built as part of the tool.

**As built (2026-12-19), differences from this table** (the code in
`app/mcp_access/actions/` is the list): these need approval because they change what customers
see or receive: `update_organization`, `update_bot`, `replace_knowledge` (also deletes the old file), channel AI
settings (one tool per platform), `update_automation`, `update_campaign_draft`, creating a
follow-up (it is later sent to the visitor). Not built, no suitable route: `get_connect_link`,
`draft_reply`, choosing which bot answers a channel, editing a follow-up.

## 5. Design

**Acting.** Same method as stage 1: each tool calls one existing route on an explicit
allowlist, in process. `require_csrf` and `get_current_user` accept the server-side MCP scope
for allowlisted method and route pairs only. Creating tools take an idempotency key so a
retried call does not create twice. Rate limits: the existing 120 requests a minute, plus a
lower limit for writes.

**Data** (new migrations): `api_tokens.areas`; `tenants.mcp_blocked_areas`; `mcp_actions`
(pending approval: connection, organization, tool, arguments, status, expiry, decided by);
`oauth_clients`, `oauth_codes`, `oauth_refresh_tokens`.

**Sign-in.** The API host is the OAuth 2.1 authorization server; the consent screen is a page
in the web app, where the person is already signed in.

- `/.well-known/oauth-protected-resource` and `/.well-known/oauth-authorization-server`;
  the 401 from `/mcp` points to the first.
- Authorization code with PKCE S256 only; the `resource` value is checked as the audience.
- Client registration: Client ID Metadata Documents, and dynamic registration as fallback.
- Redirect addresses on an allowlist: `https://claude.ai/api/mcp/auth_callback`, ChatGPT's
  (`https://chatgpt.com/connector_platform_oauth_redirect` and
  `https://chatgpt.com/connector/oauth/{id}`), and loopback for Claude Code.
- Access tokens 1 hour; refresh tokens rotate and end after 90 days. Everything that revokes
  tokens today also ends these connections.
- Behind its own flag, `MCP_OAUTH_ENABLED`, default off.
- Metadata fetching accepts only `https` addresses on allowed hosts (no server-side request
  forgery through a client ID).

Sources: [OpenAI auth](https://developers.openai.com/plugins/build/auth),
[Claude connector auth](https://claude.com/docs/connectors/building/authentication),
[MCP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization).
Re-check them when step 2 starts. Those pages do not say which ChatGPT or Claude plans allow
tools that change things, or how a custom server is added in ChatGPT today: check both first,
because a plan limit could change the order.

## 6. Work order

Each step: feature branch, draft PR, tests on a throwaway database, security review of its
own changes. A deploy happens only when the owner says.

| Step | Work | Done when |
|---|---|---|
| 1 | Deploy stage 1 with `MCP_ENABLED` on for your own organization; confirm server flags | Claude Code reads real organizations |
| 2 | Sign-in (OAuth and consent screen), read tools only | claude.ai and ChatGPT connect and list your organizations |
| 3 | Write base: areas, Owner switches, idempotency, activity page; bots and knowledge | An assistant creates a bot and adds knowledge |
| 4 | Approval queue and screen; all "needs approval" tools of step 3 | Publish and go-live happen only after approval |
| 5 | Channels and automations | Automation created by the assistant, activated by a person |
| 6 | Campaigns and templates | Draft by assistant, start by a person |
| 7 | Inbox, contacts, team (privacy and terms updated first) | Reply drafted by assistant, sent after approval |
| 8 | Full security review of the whole MCP surface | No open high or medium finding |

No Instagram receive, dispatch or send code is edited. If a step needs it, stop and ask.

**Tests per step:** flag off; tenant A and B; role, level, area and Owner switch matrix for
every tool; an approval cannot be made or decided by the assistant, runs once and expires;
revoked connection stops at once. For sign-in: wrong redirect, missing or wrong PKCE, reused
code, reused refresh token, wrong audience.

**Rollback:** turn the flags off. Migrations only add tables and columns.

## 7. Decisions for the owner

1. **Approvals** (section 2): keep them as listed (recommended), or let owner-level
   connections do some without approval? Say which.
2. **Customer data:** include inbox and contacts, off until each Owner turns them on
   (recommended)?
3. **`CLIENT_OWNED_BOTS_ENABLED`:** if it is off on the server, turn it on so clients and
   their assistants can create bots?
4. **Order:** sign-in before write tools, as in section 6 (recommended), or write tools first
   with Claude Code?
