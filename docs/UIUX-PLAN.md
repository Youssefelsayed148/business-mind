# UI/UX plan: cards, charts, buttons, automations

Status: approved by the owner 2026-12-14. Steps 1-4 built locally on 2026-12-14 (uncommitted, not deployed).
Scope: `modules/saas/apps/web` only (not the old `dashboard/`, not the website widget).

## Owner comments (screenshots of Overview, Bots, Contacts, Insights, Automations)

1. Charts and diagrams need separating colours and data insights per channel.
2. Cards need hints: what they show, which channel, all channels or not.
3. Contacts, Automations and the underlined blue buttons need proper UI.
4. Automations as cards, not a list, with a separate, modern "new automation" section that
   can take more automation types later.
5. Use shadcn components for a standard, modern look.

## Findings

- The web app has no Tailwind. shadcn needs it.
- Global unlayered `button {}` and `a {}` rules in `app/globals.css` would beat Tailwind
  utility classes, so they must move into a lower cascade layer.
- `lib/ui.tsx` is the shared kit (Button, Card, StatCard, DataTable, LinkButton). Keeping its
  API and replacing the inside upgrades many pages at once.
- `BarList` paints every bar `--chart-1`. Six chart colours already exist in `tokens.css`.
- Underlined header buttons: with `tokens.css`, `globals.css`, `bots-list.css` and
  `overview-screen.css` in a clean test page, `.link-button` has no underline and normal
  padding. The defect in the screenshots is NOT reproduced; cause unknown.
- Underlined names in Contacts and Automations tables are plain links (real).
- Timeseries (`/analytics/timeseries`) returns totals only, not per channel.

## What each number counts today

| Cards | Channels | Period |
|---|---|---|
| Waiting for a reply, Assigned to me, Unread | All, website included | Now |
| Conversations, Handoff rate (Overview) | All, website included | 30 days |
| Channel activity messages, conversations, leads, failed | WhatsApp, Messenger, Instagram; no website | 7 days |
| Connected accounts | WhatsApp, Facebook, Instagram | Now |
| Insights | Follows the channel filter | 7 / 30 / 90 days |

## Step 1 as built (2026-12-14)

- Tailwind v4 without preflight: `app/ui.css`. It only scans `components/`, so write new UI there.
- Instead of moving old element rules into a layer, they skip shadcn components
  (`:where(:not([data-slot]))`, no specificity change). This replaces the layer idea in Findings.
- shadcn components in `components/ui` (RTL on); `lib/ui.tsx` is not changed yet.
- Channel chart colours: `lib/charts/channel-colors.ts`. The existing `ChannelPill` is the channel badge.
- Not tried yet: dialog, dropdown menu, select, tooltip, table, chart. Check each when first used.
  Tooltip needs `TooltipProvider`.

## Steps 2-4 as built (2026-12-14)

- Underlined blue buttons: a global `.link-button` rule leaked from `knowledge-screen.css`; fixed there.
- Contacts: rows with avatar and channel badge, "Add contact" dialog.
- Overview and Insights: card hints and period, one colour per channel, per-channel cards,
  trend split by channel (additive `by_channel` in `analytics/handoff.py`), rule-based insight lines.
- Automations: card grid with search and filters; `/app/[tenant]/automations/new`; restyled detail
  page. A new type goes in `components/app/automations/registry.ts` and also needs a backend design.
- Legacy (non-native) automations view unchanged.
- `app/ui.css` also scans `lib/meta/components/automations.tsx`.

## Steps (one draft PR each)

### 1. Foundation
- Tailwind v4 without its global reset (preflight); confirm by trial that shadcn components
  render correctly without it.
- Map shadcn colour names to the existing tokens (light and dark stay).
- Move legacy element styles into a base layer.
- shadcn with RTL (logical classes) so `check:logical-css` keeps passing.
- Components: button, card, badge, tooltip, switch, dialog, dropdown-menu, tabs, input,
  select, textarea, table, chart. Keep Recharts 3.10.1.
- One channel colour map: WhatsApp `--chart-2`, Messenger `--chart-1`, Instagram
  `--chart-4`, Website `--chart-5`. One `ChannelBadge`.
- Widget (`.widget-frame`) must look unchanged.

### 2. Buttons, Contacts, Bots
- Real buttons (primary, outline, ghost) with icons.
- Contacts: clickable rows, avatar, channel badges, outline "Export CSV",
  "Add contact" opens a dialog.
- Bots: tidy bot cards and the required-field mark that wraps to its own line.

### 3. Overview and Insights
- Every card: title, info hint, channel scope chip, period.
- Fixed channel colours in all charts; resolved and open get their own colours.
- Per-channel summary cards from `channel_breakdown`.
- Short rule-based insight lines from measured data (no AI), for example the channel with the
  highest handoff rate.
- Trend chart split by channel: additive API change to timeseries, no migration.

### 4. Automations
- Card grid: channel, name, account, keywords, sent/matched, on/off switch, menu.
  Filter and search.
- Separate page `/app/[tenant]/automations/new`: type, account and trigger, message with live
  preview, save as draft.
- Restyle the detail page.
- Type registry on the web side (id, title, icon, channels, form, card summary). Only comment
  automations exist on the server; each new type needs its own backend design.
- Only the native Meta view (the one live on staging). Keep existing `data-testid`s.

## Checks per PR
`typecheck`, `lint`, `check:logical-css`, unit tests, the related Playwright specs (throwaway
database), before/after screenshots in dark, light and mobile. Instagram receive/dispatch/send
code is not touched.
