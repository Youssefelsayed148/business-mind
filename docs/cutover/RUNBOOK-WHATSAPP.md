# Cutover sheet: WhatsApp (first channel) - DRAFT, NOT RUN

Read `RUNBOOK-COMMON.md` first; this sheet only adds what is specific. Watch period: 72 hours (Q4). Window: quietest hours, OPEN (F8).

**Switch used.** Two possible, choose after F5:
- S1: change the WhatsApp Business Account webhook callback in the Meta app dashboard to the new host's `https://<new many host>/webhooks/meta`. Verification uses the verify token already stored on the new host (`META_WEBHOOK_VERIFY_TOKEN`, carried unchanged, never typed into chat).
- S2 (if the WhatsApp object cannot be pointed separately): keep Meta pointed at one host and use per-account delegation in Many instead.

**WhatsApp-specific checks.**
- Template sync runs hourly and account health every 15 minutes (Many beat); confirm they run once, on the new beat only.
- Campaign jobs (dispatch, reap sending messages, rollup every 5 minutes): no campaign is mid-send at the window start; pause scheduled campaigns beforehand (OPEN: how many exist, F6).
- 24-hour customer-service window and templates behave as on the test number (6E): record only that the test number differs from live numbers.
- Opt-out: only WhatsApp has opt-out handling today. Send an opt-out test message and confirm it is honoured on the new side (6E).
- Quality rating and messaging limits are shown in the Meta dashboard before and after; record both.

**Rollback specifics.** Rung 1 is delegation off for each WhatsApp account. Rung 2 is the callback switched back. Meta redelivers failed webhooks only inside its retry window (A9, OPEN).

**Sign-off.** `OPEN`
