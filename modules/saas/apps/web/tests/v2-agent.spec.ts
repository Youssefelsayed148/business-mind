/**
 * v2 customer-service agent staff UI with a MOCKED API (page.route): sidebar only when the
 * settings endpoint answers 200, calm "not available" on 404, settings save and read-only,
 * store connect/test/disconnect, action approve, tickets, refund decision, refund list and
 * the "Agent steps" panel in the inbox. The API is tested in apps/api tests/test_agent_*.py.
 */
import { expect, test, type Page, type Route } from "@playwright/test";

const T = "11111111-1111-1111-1111-111111111111";
const C = "22222222-2222-2222-2222-222222222222";
const TICKET = "33333333-3333-3333-3333-333333333333";
const REFUND = "44444444-4444-4444-4444-444444444444";
const ACTION = "55555555-5555-5555-5555-555555555555";
const INJECTED =
  '<img src=x onerror="window.__pwned=1">**bold** https://evil.example';

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
const notFound = (route: Route) =>
  json(
    route,
    { error: { code: "NOT_FOUND", message: "Resource not found." } },
    404,
  );

const CATALOG = [
  {
    name: "search_knowledge",
    tier: "read",
    verify: "none",
    needs_store: false,
    always_on: true,
  },
  {
    name: "get_order",
    tier: "read",
    verify: "L1",
    needs_store: true,
    always_on: false,
  },
  {
    name: "create_ticket",
    tier: "write_low",
    verify: "none",
    needs_store: false,
    always_on: false,
  },
  {
    name: "request_refund",
    tier: "write",
    verify: "L1",
    needs_store: true,
    always_on: false,
  },
];
const SETTINGS = {
  enabled: true,
  autonomy: "supervised",
  tools: ["create_ticket"],
  limits: { max_items: 5 },
  catalog: CATALOG,
  limit_keys: [
    "max_order_value",
    "max_items",
    "cancel_window_hours",
    "orders_per_contact_day",
  ],
};
const REFUND_ROW = {
  id: REFUND,
  ticket_id: TICKET,
  ticket_number: 7,
  contact_id: null,
  conversation_id: C,
  order_external_id: "gid://1",
  order_number: "1001",
  currency: "EGP",
  order_total: "450.00",
  requested_lines: [{ title: "Mug", quantity: 2, unit_price: "100.00" }],
  reason: "damaged",
  customer_note: INJECTED,
  status: "requested",
  decided_by: null,
  decided_at: null,
  decision_note: null,
  created_at: "2026-12-20T10:00:00Z",
};
const TICKET_ROW = {
  id: TICKET,
  number: 7,
  contact_id: null,
  conversation_id: C,
  category: "refund",
  status: "open",
  priority: "normal",
  subject: "Refund request for order #1001",
  summary: INJECTED,
  order_ref_external: "gid://1",
  source: "agent",
  assigned_user_id: null,
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T10:00:00Z",
  resolved_at: null,
};

interface Opts {
  settings?: "ok" | 404;
  putSettings?: "ok" | 404;
  store?: Record<string, unknown>;
  turns?: "ok" | 404;
}

async function mock(
  page: Page,
  opts: Opts = {},
  calls: string[] = [],
  bodies: Record<string, unknown> = {},
) {
  let store: Record<string, unknown> = opts.store ?? { connected: false };
  let refund: Record<string, unknown> = { ...REFUND_ROW };
  let ticket = { ...TICKET_ROW };
  const notes: Record<string, unknown>[] = [
    {
      id: "n1",
      author_type: "agent_ai",
      author_user_id: null,
      text: "Opened by the agent.",
      created_at: "2026-12-20T10:00:00Z",
    },
    {
      id: "n2",
      author_type: "customer",
      author_user_id: null,
      text: INJECTED,
      created_at: "2026-12-20T10:01:00Z",
    },
  ];
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/v1/", "");
    const method = req.method();
    calls.push(`${method} ${path}${url.search}`);
    if (method !== "GET" && req.postData())
      bodies[`${method} ${path}`] = req.postDataJSON();
    if (path === "auth/config") return json(route, { self_serve_signup: true });
    if (path === "auth/me")
      return json(route, {
        id: "u1",
        email: "o@example.com",
        is_platform_staff: false,
        memberships: [
          {
            tenant_id: T,
            tenant_name: "Acme",
            tenant_slug: "acme",
            role: "admin",
            status: "active",
          },
        ],
      });
    if (path.startsWith("assistant/")) return notFound(route);
    const agent = `agent/${T}/`;
    if (path.startsWith(agent)) {
      const rest = path.slice(agent.length);
      if (opts.settings === 404) return notFound(route);
      if (rest === "settings") {
        if (method === "PUT") {
          if (opts.putSettings === 404) return notFound(route);
          return json(route, {
            ...SETTINGS,
            ...(req.postDataJSON() as object),
          });
        }
        return json(route, SETTINGS);
      }
      if (rest === "store") {
        if (method === "PUT") {
          const body = req.postDataJSON() as {
            kind: string;
            endpoint: string;
            api_version?: string;
          };
          store = {
            connected: true,
            kind: body.kind,
            endpoint: body.endpoint,
            api_version: body.api_version ?? null,
            status: "active",
            last_error_code: null,
          };
          return json(route, store);
        }
        if (method === "DELETE") {
          store = { connected: false };
          return json(route, store);
        }
        return json(route, store);
      }
      if (rest === "store/test")
        return json(route, { ok: false, code: "AUTH" });
      if (rest === "actions")
        return json(route, {
          items: [
            {
              id: ACTION,
              conversation_id: C,
              tool: "cancel_order",
              summary: INJECTED,
              status: "confirmed",
              result_code: null,
              confirmed_via: "button",
              created_at: "2026-12-20T10:00:00Z",
              updated_at: "2026-12-20T10:00:00Z",
            },
            {
              id: "a2",
              conversation_id: C,
              tool: "change_address",
              summary: "Change address of order #1002",
              status: "done",
              result_code: "OK",
              confirmed_via: "button",
              created_at: "2026-12-20T09:00:00Z",
              updated_at: "2026-12-20T09:00:00Z",
            },
          ],
        });
      if (rest === `actions/${ACTION}/approve`)
        return json(route, { id: ACTION, status: "done", result_code: "OK" });
      if (rest === "tickets")
        return json(route, { items: [ticket], next_offset: null });
      if (rest === `tickets/${TICKET}`) {
        if (method === "PATCH") {
          ticket = { ...ticket, ...(req.postDataJSON() as object) };
          return json(route, ticket);
        }
        return json(route, { ...ticket, notes, refund_request: refund });
      }
      if (rest === `tickets/${TICKET}/notes`) {
        const note = {
          id: `n${notes.length + 1}`,
          author_type: "staff",
          author_user_id: "u1",
          text: (req.postDataJSON() as { text: string }).text,
          created_at: "2026-12-20T11:00:00Z",
        };
        notes.push(note);
        return json(route, note, 201);
      }
      if (rest === "refund-requests")
        return json(route, { items: [refund], next_offset: null });
      if (rest === `refund-requests/${REFUND}/decision`) {
        const body = req.postDataJSON() as { decision: string; note?: string };
        refund = {
          ...refund,
          status: body.decision === "approve" ? "approved" : "rejected",
          decided_at: "2026-12-20T12:00:00Z",
          decision_note: body.note ?? null,
        };
        return json(route, refund);
      }
      if (rest === `conversations/${C}/turns`) {
        if (opts.turns === 404) return notFound(route);
        return json(route, {
          items: [
            {
              id: "t1",
              mode: "shadow",
              outcome: "handover",
              handover_reason: "customer_asked",
              handover_summary: "Wants order 1001 today <b>x</b>",
              reply: INJECTED,
              steps: [
                {
                  step: "tool",
                  tool: "get_order",
                  outcome: "ok",
                  summary: "Order #1001: shipped",
                },
                { step: "handover", reason: "customer_asked" },
              ],
              model_calls: 2,
              visitor_message_id: null,
              created_at: "2026-12-20T10:00:00Z",
            },
          ],
        });
      }
      return notFound(route);
    }
    if (path === `tenants/${T}/conversations/${C}`)
      return json(route, {
        conversation: {
          id: C,
          bot_id: "bot",
          contact_id: null,
          channel: "website",
          mode: "ai",
          status: "open",
          assigned_user_id: null,
          tags: [],
          handoff_reason: null,
          last_message_at: null,
        },
        messages: [],
      });
    if (path.endsWith("/inbox"))
      return json(route, { conversations: [], total: 0, limit: 50, offset: 0 });
    if (path.endsWith("/counts"))
      return json(route, {
        waiting_human: 0,
        assigned_to_me: 0,
        unread_messages: 0,
        unread_conversations: 0,
      });
    if (path.endsWith("/events"))
      return route.fulfill({
        contentType: "text/event-stream",
        body: ": keep-alive\n\n",
      });
    // Lists the inbox page reads (members, tags, ...) expect arrays.
    return json(route, path.startsWith("tenants/") ? [] : {});
  });
}

async function expectNoInjectedHtml(page: Page) {
  expect(await page.locator("img[src='x']").count()).toBe(0);
  expect(
    await page.evaluate(
      () => (window as unknown as { __pwned?: number }).__pwned,
    ),
  ).toBeUndefined();
  expect(await page.locator("a[href='https://evil.example']").count()).toBe(0);
}

test("flag off: no sidebar entry and a calm not-available page", async ({
  page,
}) => {
  await mock(page, { settings: 404 });
  await page.goto(`/app/${T}/agent`);
  await expect(page.getByTestId("agent-unavailable")).toContainText(
    "not available",
  );
  await expect(page.locator(".notice[data-tone='error']")).toHaveCount(0);
  await expect(
    page
      .getByRole("navigation", { name: "Workspace navigation" })
      .getByRole("link", { name: "Agent settings" }),
  ).toHaveCount(0);
});

test("flag on: sidebar shows the agent section and settings save with tools and limits", async ({
  page,
}) => {
  const calls: string[] = [];
  const bodies: Record<string, unknown> = {};
  await mock(page, {}, calls, bodies);
  await page.goto(`/app/${T}/agent`);
  const nav = page.getByRole("navigation", { name: "Workspace navigation" });
  for (const name of [
    "Agent settings",
    "Store",
    "Actions",
    "Tickets",
    "Refunds",
  ])
    await expect(nav.getByRole("link", { name, exact: true })).toBeVisible();
  // always-on tool: on and locked; store tool without a store: off and locked.
  const always = page
    .getByTestId("agent-tool-search_knowledge")
    .locator("input");
  await expect(always).toBeChecked();
  await expect(always).toBeDisabled();
  const store = page.getByTestId("agent-tool-get_order").locator("input");
  await expect(store).toBeDisabled();
  await expect(page.getByTestId("agent-tool-get_order")).toContainText(
    "Connect a store first",
  );
  await expect(
    page.getByTestId("agent-tool-create_ticket").locator("input"),
  ).toBeChecked();
  await expect(page.getByTestId("agent-limit-max_items")).toHaveValue("5");
  // change autonomy, a limit, and save
  await page.getByLabel(/Autonomous/).check();
  await page.getByTestId("agent-limit-max_order_value").fill("2500");
  await page.getByTestId("agent-limit-max_items").fill("");
  await page.getByTestId("agent-save").click();
  await expect(page.getByText("Agent settings saved.")).toBeVisible();
  expect(bodies[`PUT agent/${T}/settings`]).toEqual({
    enabled: true,
    autonomy: "autonomous",
    tools: ["create_ticket"],
    limits: { max_order_value: 2500 },
  });
});

test("settings PUT 404 shows read-only, not an error", async ({ page }) => {
  await mock(page, { putSettings: 404 });
  await page.goto(`/app/${T}/agent`);
  await page.getByTestId("agent-save").click();
  await expect(page.getByTestId("agent-read-only")).toContainText(
    "You can view but not change these settings",
  );
  await expect(page.getByTestId("agent-save")).toHaveCount(0);
  await expect(page.locator(".notice[data-tone='error']")).toHaveCount(0);
});

test("store: connect Shopify with a write-only token, test, then disconnect with confirm", async ({
  page,
}) => {
  const bodies: Record<string, unknown> = {};
  await mock(page, {}, [], bodies);
  await page.goto(`/app/${T}/agent/store`);
  const credential = page.getByTestId("store-credential");
  await expect(credential).toHaveAttribute("type", "password");
  await expect(credential).toHaveValue("");
  await expect(page.getByText("Stored encrypted")).toBeVisible();
  await page.getByTestId("store-endpoint").fill("acme.myshopify.com");
  await credential.fill("shpat_secret_value_123");
  await page.getByTestId("store-save").click();
  await expect(page.getByTestId("store-connected")).toContainText(
    "acme.myshopify.com",
  );
  expect(bodies[`PUT agent/${T}/store`]).toEqual({
    kind: "shopify",
    endpoint: "acme.myshopify.com",
    credential: "shpat_secret_value_123",
  });
  // the secret is not on the page any more
  await expect(page.getByTestId("store-credential")).toHaveCount(0);
  expect(await page.content()).not.toContain("shpat_secret_value_123");
  await page.getByTestId("store-test").click();
  await expect(
    page.getByText("The store refused the token or key"),
  ).toBeVisible();
  await page.getByTestId("store-disconnect").click();
  await expect(page.getByTestId("store-disconnect-dialog")).toBeVisible();
  await page.getByTestId("store-disconnect-confirm").click();
  await expect(page.getByText("Store disconnected.")).toBeVisible();
  await expect(page.getByTestId("store-form")).toBeVisible();
});

test("actions: supervised approve shows the server summary as plain text", async ({
  page,
}) => {
  const calls: string[] = [];
  await mock(page, {}, calls);
  await page.goto(`/app/${T}/agent/actions`);
  await expect(page.getByTestId("actions-supervised")).toBeVisible();
  await expect(page.getByTestId("action-approve-a2")).toHaveCount(0);
  await page.getByTestId(`action-approve-${ACTION}`).click();
  await expect(page.getByTestId("action-dialog-summary")).toHaveText(INJECTED);
  await expectNoInjectedHtml(page);
  expect(calls.some((c) => c.endsWith("/approve"))).toBe(false);
  await page.getByTestId("action-dialog-confirm").click();
  await expect(page.getByText("Approved. Result: Done.")).toBeVisible();
  expect(
    calls.filter((c) => c === `POST agent/${T}/actions/${ACTION}/approve`),
  ).toHaveLength(1);
  await page.getByTestId("actions-status").selectOption("confirmed");
  await expect
    .poll(() => calls.some((c) => c.includes("actions?status=confirmed")))
    .toBe(true);
});

test("tickets: list, detail with notes, status change, staff note, refund decision", async ({
  page,
}) => {
  const bodies: Record<string, unknown> = {};
  await mock(
    page,
    {
      store: {
        connected: true,
        kind: "shopify",
        endpoint: "a.myshopify.com",
        status: "active",
      },
    },
    [],
    bodies,
  );
  await page.goto(`/app/${T}/agent/tickets`);
  await page.getByRole("link", { name: "#7" }).click();
  await expect(page).toHaveURL(new RegExp(`/agent/tickets/${TICKET}$`));
  await expect(page.getByTestId("ticket-summary")).toHaveText(INJECTED);
  await expect(page.getByTestId("note-author")).toHaveText([
    "AI agent",
    "Customer",
  ]);
  await expectNoInjectedHtml(page);
  await page.getByTestId("ticket-status").selectOption("pending");
  await expect(page.getByText("Ticket updated.")).toBeVisible();
  expect(bodies[`PATCH agent/${T}/tickets/${TICKET}`]).toEqual({
    status: "pending",
  });
  await page.getByTestId("ticket-note").fill("Called the customer.");
  await page.getByTestId("ticket-note-add").click();
  await expect(page.getByTestId("note-author")).toHaveText([
    "AI agent",
    "Customer",
    "Staff",
  ]);
  // refund: the no-money note is always there; approve goes through a confirm dialog
  await expect(page.getByTestId("refund-no-money")).toContainText(
    "does not move any money",
  );
  await page.getByTestId("refund-note").fill("Photo looks fine");
  await page.getByTestId("refund-approve").click();
  await expect(page.getByTestId("refund-dialog")).toContainText(
    "No money is moved by Business Mind",
  );
  await page.getByTestId("refund-dialog-confirm").click();
  await expect(page.getByText("Decision recorded: approved.")).toBeVisible();
  expect(bodies[`POST agent/${T}/refund-requests/${REFUND}/decision`]).toEqual({
    decision: "approve",
    note: "Photo looks fine",
  });
  await expect(page.getByTestId("refund-approve")).toHaveCount(0);
});

test("refunds list links to the ticket", async ({ page }) => {
  await mock(page);
  await page.goto(`/app/${T}/agent/refunds`);
  await expect(page.getByTestId("refunds-table")).toContainText("450.00 EGP");
  await page.getByRole("link", { name: "Ticket #7" }).click();
  await expect(page).toHaveURL(new RegExp(`/agent/tickets/${TICKET}$`));
});

test("inbox: agent steps panel shows steps and a shadow draft as plain text", async ({
  page,
}) => {
  await mock(page);
  await page.goto(`/app/${T}/inbox/${C}`);
  const panel = page.getByTestId("agent-steps");
  await expect(panel).toBeVisible();
  await panel.locator("summary").click();
  await expect(panel).toContainText("Handover reason: Customer asked");
  await expect(panel.getByTestId("agent-handover-summary")).toHaveText(
    "What the customer needs: Wants order 1001 today <b>x</b>",
  );
  await expect(panel).toContainText("Order details: Ok");
  await expect(panel).toContainText("Order #1001: shipped");
  await expect(panel).toContainText("Draft (not sent)");
  await expect(panel.getByTestId("agent-reply")).toHaveText(INJECTED);
  await expectNoInjectedHtml(page);
});

test("inbox: a real handover opens the panel on the summary", async ({
  page,
}) => {
  await mock(page);
  await page.route("**/conversations/*/turns", (route) =>
    json(route, {
      items: [
        {
          id: "t2",
          mode: "supervised",
          outcome: "handover",
          handover_reason: "customer_asked",
          handover_summary: "Wants order 1001 today",
          reply: null,
          steps: [],
          model_calls: 1,
          visitor_message_id: null,
          created_at: "2026-12-20T10:00:00Z",
        },
      ],
    }),
  );
  await page.goto(`/app/${T}/inbox/${C}`);
  // Visible without opening anything.
  await expect(page.getByTestId("agent-handover-summary")).toBeVisible();
});

test("inbox: agent steps panel is hidden when the endpoint answers 404", async ({
  page,
}) => {
  await mock(page, { turns: 404 });
  await page.goto(`/app/${T}/inbox/${C}`);
  await expect(
    page.getByRole("complementary", { name: "Conversation details" }),
  ).toBeVisible();
  await expect(page.getByTestId("agent-steps")).toHaveCount(0);
});

test("phone: agent pages fit 360px in Arabic RTL; tables become cards", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await mock(page);
  for (const path of [
    "agent",
    "agent/store",
    "agent/actions",
    "agent/tickets",
    "agent/refunds",
  ]) {
    await page.goto(`/app/${T}/${path}`);
    await page.locator("html").evaluate((el) => el.setAttribute("dir", "rtl"));
    await expect(page.getByTestId("agent-tabs")).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
      path,
    ).toBeTruthy();
  }
  // on the refunds page each row is a card with labelled values
  await expect(
    page.locator('[data-testid="refunds-table"] td[data-label="Reason"]'),
  ).toBeVisible();
});
