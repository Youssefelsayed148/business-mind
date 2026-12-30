# Rules for this repository (binding)

Business Mind: one platform for customer conversations (web app and API in modules/saas).
ManyOsirisChat was removed from this repository; its code is in the Git history only.
Read docs/MERGE-PLAN.md and docs/MERGE-PROGRESS.md first.

1. The old repositories (ManyOsirisChat, Saas-Chatbot) are read-only references; never modify or push to them.
2. Never open, print or commit .env, tokens or secrets (incl. "popeye access token.txt").
   No live Meta tokens, webhooks or databases; no real Meta/OpenAI calls.
   Tests: throwaway DB only, APP_ENV=test and TEST_DATABASE_URL set explicitly, print host/name first.
3. Plan first, wait for OK, then act; do not re-ask each step after approval.
4. Reversible changes only; feature branches; draft PRs; no push to main, no force-push, no tags.
5. Never invent results; report exact commands and outcomes.
6. Update docs/MERGE-PROGRESS.md at the end of every session.
