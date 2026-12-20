# v2 agent runbook

## Settings (environment, typed by the owner; never in git or chat)
| Variable | Needed | Notes |
|---|---|---|
| `AGENT_ENABLED` | to turn the feature on | Off: today's behaviour, every `/api/v1/agent/*` route is 404 |
| `AGENT_SIGNING_KEY` | when on | ≥ 32 characters. Signs confirm tokens and derives confirm codes and code hashes. Rotating it invalidates open proposals (they expire in 10 minutes anyway) |
| `AGENT_STORE_ENCRYPTION_KEYS` | when on in production | Comma-separated Fernet keys, newest first. Old keys stay listed until every store connection has been saved again |
| `AGENT_TURNS_PER_CONVERSATION_HOUR` | optional | Default 30. Above it the agent hands over without a model call |

## Turning it on for one organization
1. Flag on, keys set, app restarted.
2. Organization → Agent → Store: connect Shopify (shop domain + Admin API token with `read_products`, `read_orders`, `read_customers`; add `write_draft_orders` for orders, `write_orders` only if cancel/address change is wanted) or a custom store (base URL + signing key, see `V2-CUSTOM-STORE-CONTRACT.md`). Press Test.
3. Agent → Settings: enable, autonomy **shadow**, switch on the read tools. Leave it at least a few days; read the agent steps on conversations ("Draft (not sent)").
4. **Supervised**: the agent answers; every order change the customer confirms waits in Agent → Actions for a person to approve.
5. **Autonomous**: confirmed changes run at once, within the limits (max order value, max items, orders per contact per day, cancel window hours).

## Kill switches (fastest first)
1. Organization: Agent → Settings → disable (or autonomy back to shadow). Takes effect on the next message.
2. One tool: switch it off in the same page.
3. Everyone: `AGENT_ENABLED=false` and restart.
4. Store: Agent → Store → Disconnect (the agent then has no store tools).

## Watching it
- `GET /api/v1/agent/{tenant}/stats?days=7`: turns by mode and outcome, model calls, handover reasons, actions by tool and status.
- Worrying signs: many `reply_blocked_*` (the model tries to send foreign links or contacts: look at the steps), `store_unavailable` (store down or token revoked: Test the store), `verification_locked` (someone guessing), actions stuck in `unknown` (check the order in the store and close it by hand), `confirmed` actions older than a few hours in supervised mode.

## Incidents
- **Wrong action done**: find it in Agent → Actions (summary, who confirmed, result). Undo it in the store. The ledger row is the record; it is not edited.
- **Action `unknown`**: the store did not answer after the request was sent and a re-read could not tell. Check the order in the store; tell the customer from the inbox.
- **Suspected prompt injection**: the agent is bounded (customer's own data, fixed tools, confirmations written by the server). Switch the organization to shadow, read the steps of the conversation, report the text to the developers so it joins the injection suite.
- **Token leak suspected**: revoke the token in Shopify / rotate the custom signing key, save the new one, Test.

## Erasure
Erasing a contact or a conversation also removes their tickets, notes, refund requests, verification records, refs, agent turns and actions (database cascades). Nothing agent-related is kept in the audit beyond tool names, statuses and ids.
