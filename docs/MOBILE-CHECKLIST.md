# Real-phone checklist (about 20 minutes)

Do this once on a real iPhone (Safari) and once on a real Android phone (Chrome), after the phone-layout PRs are
merged and deployed to a test environment. The automated harness cannot check the items below.

Use a test organization. Do not use a live Meta number or live customer data.

## Both phones
1. Sign in. Rotate the phone to landscape and back; nothing should be cut off.
2. Tap each item of the bottom/top navigation; the page title and tabs fit the screen, tab rows swipe sideways.
3. **Inbox:** open a conversation. The thread uses the whole screen. Tap the reply box: the keyboard must not hide
   the send button. Send a reply, add a note, take over, return to AI, open the details sheet, resolve.
4. **Tables:** Contacts, Members, Campaigns show as cards with labelled values. Tap a card to open it.
5. **Forms:** Bot settings sections fold. Open one, edit a field, tap Save (the sticky Save bar stays above the
   keyboard). Create a contact in the bottom sheet.
6. **Knowledge:** pick a file from the phone's storage and ingest it.
7. **Account:** create an AI access token, copy it. Open AI approvals and approve/reject an action.
8. **Assistant:** tap the assistant icon in the header; ask a question; close it.
9. **Staff console** (staff account only): Organizations, Clients, Operations, Bots lists fit and scroll.
10. **Widget** on a real website (not this app): load the one-line script tag on a test page, tap the bubble, type a
    message (iOS must not zoom into the box), send, close.
11. **Public pages:** accept-invite link, reset-password link, opt-in link, privacy/data-deletion pages.
12. Arabic: switch the language to Arabic; layout mirrors, nothing runs off the left edge.

## iPhone only
- Notch/home bar: the assistant button and sticky bars sit above the home indicator.
- Pull the page down: no sideways drift anywhere.

## Android only
- Back gesture closes a sheet or dialog before leaving the page.

Write down anything that is off with the page, the phone model and the browser version.
