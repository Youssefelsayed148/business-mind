# Meta App Review: Business Mind

App "Business Mind" (`1184934393886485`). Product: https://business-mind.theosirislabs.com.
Facts about the app's Meta state were read on 2026-12-13; re-check them in the dashboard before
submitting. This replaces `meta-app-review-submission.md`, which describes the old two-product setup.

## 1. Order of work

1. Deploy the current code to staging and set `INSTAGRAM_COMMENT_POLL_ENABLED=true` in the server
   `.env.saas`. Without it Instagram comments are not seen until Advanced Access is granted.
2. Run every flow in section 3 end to end with accounts that have a role on the app.
3. Finish the dashboard checklist (section 5).
4. Make at least one successful API call with every permission in section 2 (the flows do this),
   then wait up to 24 hours for the dashboard to count them.
5. Record the screencasts, fill the permission descriptions, submit.
6. After approval: set `INSTAGRAM_COMMENT_POLL_ENABLED=false` and test a comment again.

Keep the app **Live**. In Development mode real webhooks are not delivered.

## 2. Permissions and the text to paste

Request only these. `instagram_content_publish`, `ads_read` and `ads_management` are not used by the
product: remove them from the Instagram login configuration before submitting.

| Permission | Use (paste into the form) |
| --- | --- |
| `public_profile` | Identifies the business user who connects their Page and Instagram account. |
| `pages_show_list` | After the business signs in, Business Mind lists the Pages they chose to share so the selected Page can be connected to their organization. |
| `pages_manage_metadata` | Business Mind subscribes the connected Page to webhooks (messages, postbacks, feed) so customer messages and comments reach the business's inbox. |
| `pages_messaging` | The business answers customers who message its Page, with an agent or its assistant, and sends one private reply to a comment that matches a keyword the business set. |
| `pages_read_engagement` | Reads the connected Page's posts so the business can choose which post an automation applies to, and receives new comments on them. |
| `pages_read_user_content` | Reads customers' comments on the Page's posts to match the business's keywords. |
| `pages_manage_engagement` | Posts the business's public reply under a comment that matched an automation. |
| `instagram_basic` | Reads the connected Instagram professional account's name and its recent posts, to show the connected account and to choose the post for an automation. |
| `instagram_manage_messages` | The business receives and answers Instagram direct messages, and sends one private reply to a comment that matches its keyword. |
| `instagram_manage_comments` | Reads comments on the business's own posts to match keywords, and posts the business's public reply. |
| `business_management` | Lets a business whose Page and Instagram account belong to a Meta business portfolio share them. Remove it if connecting works without it. |
| `whatsapp_business_management` | Connects the business's WhatsApp number (Embedded Signup), subscribes its account to webhooks, and lists and syncs its message templates and number quality. |
| `whatsapp_business_messaging` | Sends and receives customer service messages, and sends approved templates to customers who opted in. |

Data handling answers: customer messages and comments are stored per organization, shown only to that
organization's members, used to answer that business's customers, and deleted on request
(https://business-mind.theosirislabs.com/data-deletion). Replies may be written by AI. Meta access
tokens are encrypted at rest and never shown.

## 3. Screencasts

One video per flow, English UI, the real staging site, showing the Meta consent screen with the
permissions, the action in Business Mind, and the result in Instagram, Messenger or WhatsApp. Use
test accounts only; never show a token, password or real customer data.

1. **Connect.** Sign in, open the organization, **Channels** → connect Facebook Page and Instagram
   through Facebook Login for Business. Show the granted permissions and the connected names.
2. **Instagram direct message.** A second account messages the business; show it in
   **Conversations**; answer from Business Mind; show the answer in Instagram.
3. **Instagram comment.** **Automations** → new Instagram automation (keyword, one post, private
   message, public reply). The second account comments the keyword; show the public reply and the
   private message. Allow about a minute while comment polling is on.
4. **Facebook Page.** The same as 2 and 3 with the Page.
5. **WhatsApp messages.** Message the business number; show it in **Conversations**; reply.
6. **WhatsApp templates.** **WhatsApp** → sync templates, show one approved template, send it to an
   opted-in test number, show it arriving.

For flows 2 to 4 the business must have **Allow access to messages** on (Instagram → Settings →
Messages and story replies → Message controls), and the second account needs a role on the app until
Advanced Access is granted.

## 4. Reviewer instructions

Paste into the submission, after creating a login only for Meta reviewers (the owner types the
password into Meta's form; it is not written down here):

> 1. Open https://business-mind.theosirislabs.com/login and sign in with the supplied test account.
> 2. Open the organization "Meta Review".
> 3. Channels: connect a Facebook Page and its Instagram professional account.
> 4. Automations: create an Instagram comment automation with the keyword `price`.
> 5. From another account, comment `price` on a post of the connected account. Within two minutes
>    you receive a private message and a public reply.
> 6. Send the connected account a direct message and answer it under Conversations.

Before submitting: create that account and organization, give it a plan that allows one Page, one
Instagram account and one WhatsApp number, and run these steps once exactly as written.

## 5. Dashboard checklist (owner)

- [ ] App icon (1024×1024), a specific category, verified contact email.
- [ ] Privacy, terms and data deletion URLs open without signing in (set; re-check).
- [ ] App Review → Requests: find out whether an earlier request is in review. On 2026-12-13 the API
      reported both "previous submission in review" and "unsubmitted".
- [ ] Add `instagram_basic`, `instagram_manage_messages`, `instagram_manage_comments` to the request
      (the draft of 2026-12-13 did not include them).
- [ ] Instagram login configuration: remove content publishing and ads permissions.
- [ ] Data use checkup complete; business verification still shows as verified.
- [ ] Webhooks subscribed: `page` (messages, messaging_postbacks, feed), `instagram` (comments,
      messages, messaging_postbacks, message_reactions), `whatsapp_business_account`.
- [ ] Turn off "allow API access to app settings" when setup ends.

## 6. Not yet proven

- Instagram direct messages arriving on staging (none were stored up to 2026-12-13). Check the message
  access setting and that the sender has an app role.
- Comment automations: on 2026-12-13 the owner reported the private reply arriving (message requests)
  for an account without an app role too. One observation; do not rely on it for reviewers.
- Facebook Page messages and comments end to end.
- Choosing one Page when a grant holds several is not built; share exactly one Page.
- Database backups do not cover Business Mind on the shared machine. Fix before real customer data.
