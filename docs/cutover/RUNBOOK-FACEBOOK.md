# Cutover sheet: Facebook Messenger and page comments (second channel) - DRAFT, NOT RUN

Read `RUNBOOK-COMMON.md` first. Starts only after WhatsApp's watch period ended with `CONTINUE`. Watch period: 72 hours (Q4).

**Switch used.** S1: the Page webhook callback in the Meta app dashboard (one callback per object, F5 OPEN) or S2: per-account delegation in Many.

**Facebook-specific checks.**
- Page access tokens decrypt on the new host (A7 key check, column `facebook_tokens.access_token`); a failed row blocks the window.
- Comment automation (campaigns and keywords): pause active campaigns before the window; confirm the per-user cooldown table (`facebook_user_cooldowns`) came across with the copy so users are not messaged twice.
- Opt-out: none exists for Facebook (open finding from 6E). State to the owner before the window whether this is acceptable; if not, the window waits.
- Send a test comment and a test message from a test user; confirm a single reply.

**Rollback specifics.** Same ladder as common; Page subscriptions must show the old callback again after rung 2.

**Sign-off.** `OPEN`
