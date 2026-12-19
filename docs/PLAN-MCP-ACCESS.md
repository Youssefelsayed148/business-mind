# Plan: MCP access for Claude and ChatGPT

Status: APPROVED by the owner 2026-12-19, with the recommended answers to section 7 (items 1 to 3).
Steps 0 to 3 are built.

## 1. Goal

One person who belongs to several client organizations connects an AI assistant to
Business Mind and lets it work across the organizations they choose, with the access
level they choose.

Multi-organization access needs no new code: each client invites the person from the
Team page. (Read in the code, not yet tested end to end; step 0.)

## 2. Access levels

Chosen per token, together with the list of organizations.

| Level | Can read data | Can change things |
|---|---|---|
| `read` (Read only) | yes | no |
| `write` (Write only) | no, only the directory below | yes |
| `owner` (Read and write) | yes | yes |

- **Directory:** every level can list the chosen organizations and their bots (names, IDs
  and status only). Without it a write-only token cannot name what it changes.
- **Write only:** a write answers with the ID and status of what changed, not the stored
  content. Error messages carry no stored data.
- `owner` is the token level, not the organization role. It never raises the person's role.
- **Effective access = token level AND the person's role in that organization AND the
  token's organization list.** It is checked on every call, so removing the person from
  an organization cuts off the token there at once.
- **Proposed default:** deleting, disconnecting and sending messages or campaigns are not
  done directly by the AI at any level. It prepares a draft; a person approves it in the app.

## 3. Design

- **Endpoint:** `/mcp` (Streamable HTTP) inside `saas-api`. The API host already forwards
  every path to `saas-api` (`nginx/unified.conf`), so no nginx or host change is expected.
- **Flag:** `MCP_ENABLED`, default off. Off means `/mcp` and the token routes answer 404.
- **Reuse, not a second implementation:** each tool maps to one existing API route on an
  explicit allowlist, called inside the same process. Role checks, tenant filters, plan
  entitlements and response schemas stay the ones already tested. The token identity is
  passed in the server-side request scope, which a network client cannot set.
- **Bearer tokens work only on `/mcp`.** The normal REST API keeps accepting only the
  browser session.
- **Library:** the official `mcp` Python package, pinned. Check it against the pinned
  FastAPI and Pydantic versions before committing to it.
- **Frozen code:** no edit to Instagram receive, dispatch or send code. If one turns out to
  be needed, stop and ask.

### Data (migration `0050_api_tokens`)

- `api_tokens`: `id`, `user_id`, `name`, `token_hash`, `prefix`, `access_level`
  (`read` / `write` / `owner`, check constraint), `expires_at`, `revoked_at`,
  `last_used_at`, `created_at`.
- `api_token_tenants`: `token_id`, `tenant_id`.
- `tenants.mcp_access_blocked`: set by the organization's Owner (or platform staff) with
  `PUT /api/v1/tenants/{tenant_id}/mcp-access`.

### Security rules

- The token is shown once. Only its hash is stored, as for sessions.
- Expiry is required: 30 days by default, 90 at most.
- Creating a token needs a browser session, CSRF, a verified email where that is enforced,
  and MFA where the role requires it.
- Password reset or change, MFA reset, staff password reset, account deactivation and
  "sign out everywhere" also revoke tokens.
- Platform staff accounts cannot create tokens (they can act in every organization).
- Rate limit per token, using the existing `rate_limit` counters.
- Every call is audited per organization: person, token, tool, result. No message content.
- An organization outside the token's list answers "not found".
- Customer content (inbox, contacts, leads, top and unanswered questions, automation logs)
  is left out. Customer text can carry instructions aimed at the AI. If added later, it is
  a separate permission, off by default.

## 4. Tools

### Stage 1: read

| Tool | Returns | Levels |
|---|---|---|
| `list_organizations` | name, ID, my role | all |
| `list_bots` | name, ID, status | all |
| `get_organization` | summary, plan, usage and limits | read, owner |
| `get_bot` | settings and readiness | read, owner |
| `list_knowledge` | sources and their ingestion status | read, owner |
| `list_channels` | connected WhatsApp, Facebook, Instagram and website channels | read, owner |
| `list_automations` | automations and their state | read, owner |
| `list_campaigns` | WhatsApp campaigns and their totals | read, owner |
| `get_analytics` | summary and volume numbers for a bot | read, owner |

A tool fails with a plain message where the person's role does not allow the route.

Connect Claude Code (the token is shown once on the Account page):

```
claude mcp add --transport http business-mind https://<API host>/mcp --header "Authorization: Bearer <token>"
```

### Stage 2: write (`write` and `owner`)

`create_bot`, `update_bot`, `add_knowledge`, `publish_knowledge`, `create_automation`,
`update_automation`, `create_campaign_draft`, and `get_connect_link` (returns a link to
the Channels page; a person finishes the Meta login).

Before stage 2: confirm which of these routes a client Admin can call today (publishing a
knowledge revision is staff only), and design the approval screen for drafts.

Creating organizations is not included: a client account keeps one organization
(2026-12-16), and each client creates their own.

### Stage 3: sign-in for claude.ai and ChatGPT

OAuth 2.1 with PKCE and a consent screen that offers the same levels and organization list.
ChatGPT developer mode supports OAuth or no authentication
(<https://developers.openai.com/api/docs/guides/developer-mode>). Claude's web requirements
still need to be checked against Anthropic's documentation. Stages 1 and 2 are used from
Claude Code with a token.

## 5. Work order

Each step is a feature branch and a draft PR.

| Step | Work | Done when |
|---|---|---|
| 0 | Test the invite path: a second account invited as Admin into two organizations | Both show on `/app`; channels, inbox and bot settings work |
| 1 | Migration, token service and routes, tests | Tokens can be created, listed, revoked |
| 2 | "AI access" section on the Account page (level, organizations, expiry) | Token shown once; revoke works |
| 3 | `/mcp` with the stage 1 tools | Claude Code lists and reads across two test organizations |
| 4 | Security review, then deploy with the flag off; turn on when the owner says | Flag-on check on the server |
| 5 | Stage 2, planned in detail first | |
| 6 | Stage 3, planned in detail first | |

## 6. Tests

Throwaway database only (`APP_ENV=test`, `TEST_DATABASE_URL` set explicitly).

- Flag off: `/mcp` and token routes answer 404; existing behaviour unchanged.
- Tenant A and B: a token for A gets "not found" for B, also when the person belongs to B.
- Level matrix: each tool with `read`, `write` and `owner`.
- Role matrix: viewer, agent, manager, admin and owner never get more than in the web app.
- Revoked, expired and unknown tokens; removed membership; deactivated account.
- A bearer token is refused on the normal REST routes.
- Audit rows and rate limit.
- The allowlist contains only the intended routes, and only `GET` in stage 1.

**Rollback:** turn `MCP_ENABLED` off. The migration only adds tables.

## 7. Open decisions

1. **Client consent.** Data read through MCP goes to Anthropic or OpenAI. Should a client
   Owner be able to see and block this for their organization, and do the privacy and terms
   pages need a line? Recommended: yes to both, before real client data is used.
2. **Your account.** If your everyday account is platform staff, use a separate normal
   account for client work. OK?
3. **Approval default** (section 2): keep it, or let `owner` tokens send and delete directly?
4. **Live channels** (step 3): `list_channels` reads the native Meta accounts and the
   platform's channel connections. Automations and campaigns read the native tables. Nothing
   is read through the Many proxy, so anything connected only in Many is not listed.
