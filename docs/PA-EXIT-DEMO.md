# Phase A exit demo on mocks

Status: 2026-12-10, branch `claude/pa-a2-walk-exit-demo-2026-12-10`. Plan: `docs/POST-D-PLAN.md` (Phase A, "Exit demo").

## What it proves

`modules/saas/apps/api/tests/test_pa_exit_demo.py` runs the exit story end to end, with the same HTTP calls the web app makes and the real worker dispatch (`claim_job` + `execute_claimed_job`):

1. A stranger signs up as the `/register` page does: `POST /api/v1/auth/register`, then `POST /api/v1/provisioning/self-service` (organization plus its first bot).
2. They are the organization's Owner (`/summary` says `owner`; `memberships.org_role = owner`), with the production default `signup_creator_owner` on and identity v2 on.
3. They connect a WhatsApp number natively: `GET .../meta/whatsapp/connect/start`, then `POST .../connect/callback`; the seven Embedded Signup Graph answers come from `MockGraphTransport`. The account appears in `GET .../meta/whatsapp/accounts`.
4. A customer message arrives through `POST /api/meta/webhook`, signed with HMAC-SHA256 over the raw body with the test app secret (a forged signature is refused). The worker runs `meta_webhook_process`, `channel_inbound` and the bot's `channel_send` (the bot's answer is a fixed stub; no model call).
5. The message is in `GET .../inbox` and `GET .../conversations/{id}` (contact name from the WhatsApp profile).
6. The Owner takes over and answers (`POST .../conversations/{id}/takeover`, `POST .../conversations/{id}/messages`). The worker's `channel_send` goes through the native WhatsApp sender: the test asserts the mocked Graph call `POST /{phone_number_id}/messages` with the stored token and body `{"messaging_product": "whatsapp", "to": <customer>, "type": "text", "text": {"body": <answer>}}`, and the stored provider message id.

A third test checks that with `META_NATIVE_ENABLED` off the webhook answers 404.

No Meta, OpenAI or mail call. Fake secrets only, generated or fixed in the test.

## Gap found by the demo (fixed 2026-12-10)

The real receiver path dropped inbound WhatsApp messages: `app/meta/webhooks/whatsapp.py` stores a message change as `{"sender_wa_id", "sender_profile_name", ..., "raw": <Meta message>}`, while `app/meta/whatsapp/processors.parse_message` read only `{"message": <raw>, "profile_name"}` or the raw object, found no `from` and logged "invalid WA ID". The D2a tests called `dispatch` with the processor's shape and never saw it. Fixed: `parse_message` now also reads `raw` and `sender_profile_name`. The test-only bridge and the xfail mark are gone; the file now has:

| Test | Result |
|---|---|
| `test_exit_demo_end_to_end_through_the_real_receiver` | passes: sign-up, Owner, native connect (mocked Graph), signed webhook, inbox, takeover, Owner reply, mocked Graph send |
| `test_flag_off_the_demo_routes_are_unknown` | passes |

## Run

From `modules/saas/apps/api`, on a throwaway database only:

```bash
APP_ENV=test ENVIRONMENT=test TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55480/<base> \
  python -m pytest -q tests/test_pa_exit_demo.py
```

## The real-number demo

The plan's exit demo with the Meta test WhatsApp number (a private window, a real sign-up, the real Embedded Signup, a real message from a phone) needs the owner's OK before the first real Meta call, and the owner's choice of Meta assets (`docs/POST-D-PLAN.md` section 4). Before it: fix the gap above, and the `/app` blank page after sign-up found by the A2 walk (`docs/A2-WALK.md`).
