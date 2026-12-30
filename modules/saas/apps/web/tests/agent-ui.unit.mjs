/* v2 agent screens: pure helpers (lib/agent-ui.ts), loaded through the installed TypeScript compiler. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import Module from "node:module";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const filename = fileURLToPath(new URL("../lib/agent-ui.ts", import.meta.url));
const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS },
}).outputText;
const mod = new Module(filename);
mod.filename = filename;
mod.paths = Module._nodeModulePaths(path.dirname(filename));
mod._compile(compiled, filename);
const ui = mod.exports;

const CATALOG = [
  {
    name: "request_refund",
    tier: "write",
    verify: "L1",
    needs_store: true,
    always_on: false,
  },
  {
    name: "search_knowledge",
    tier: "read",
    verify: "none",
    needs_store: false,
    always_on: true,
  },
  {
    name: "create_ticket",
    tier: "write_low",
    verify: "none",
    needs_store: false,
    always_on: false,
  },
  {
    name: "get_order",
    tier: "read",
    verify: "L1",
    needs_store: true,
    always_on: false,
  },
  {
    name: "verify_customer",
    tier: "identity",
    verify: "none",
    needs_store: true,
    always_on: false,
  },
  {
    name: "mystery",
    tier: "brand_new",
    verify: "none",
    needs_store: false,
    always_on: false,
  },
];

test("tools are grouped by tier in a fixed order, unknown tiers last", () => {
  const groups = ui.groupByTier(CATALOG);
  assert.deepEqual(
    groups.map((g) => g.tier),
    ["read", "identity", "write_low", "write", "brand_new"],
  );
  assert.deepEqual(
    groups[0].tools.map((t) => t.name),
    ["search_knowledge", "get_order"],
  );
});

test("always-on tools are locked on; store tools are locked without a store", () => {
  const [refund, knowledge, ticket] = CATALOG;
  assert.equal(ui.toolLock(knowledge, false).locked, true);
  assert.match(ui.toolLock(knowledge, true).reason, /Always on/);
  assert.equal(ui.toolLock(refund, false).locked, true);
  assert.match(ui.toolLock(refund, false).reason, /Connect a store/);
  assert.equal(ui.toolLock(refund, true).locked, false);
  assert.equal(ui.toolLock(ticket, false).locked, false);
});

test("only switched-on, not-always-on tools are saved, sorted", () => {
  const on = new Set([
    "search_knowledge",
    "request_refund",
    "create_ticket",
    "nope",
  ]);
  assert.deepEqual(ui.toolsToSave(CATALOG, on), [
    "create_ticket",
    "request_refund",
  ]);
});

test("limits: empty means no limit, whole numbers only, capped", () => {
  const keys = ["max_order_value", "max_items", "cancel_window_hours"];
  assert.deepEqual(
    ui.parseLimits(keys, {
      max_order_value: " 500 ",
      max_items: "",
      cancel_window_hours: "0",
    }),
    { ok: true, limits: { max_order_value: 500, cancel_window_hours: 0 } },
  );
  assert.deepEqual(ui.parseLimits(keys, { max_items: "-1" }), {
    ok: false,
    key: "max_items",
  });
  assert.deepEqual(ui.parseLimits(keys, { max_items: "2.5" }), {
    ok: false,
    key: "max_items",
  });
  assert.deepEqual(ui.parseLimits(keys, { max_items: "1e3" }), {
    ok: false,
    key: "max_items",
  });
  assert.deepEqual(ui.parseLimits(keys, { max_order_value: "10000001" }), {
    ok: false,
    key: "max_order_value",
  });
  assert.deepEqual(ui.parseLimits(keys, { max_order_value: "10000000" }), {
    ok: true,
    limits: { max_order_value: 10000000 },
  });
  // A key the server did not list is never sent.
  assert.deepEqual(ui.parseLimits(keys, { other: "5" }), {
    ok: true,
    limits: {},
  });
});

test("steps are described as plain text", () => {
  assert.equal(
    ui.describeStep({ step: "tool", tool: "get_order", outcome: "ok" }),
    "Order details: Ok",
  );
  assert.equal(
    ui.describeStep({ step: "handover", reason: "customer_asked" }),
    "Handed over: Customer asked",
  );
  assert.equal(ui.describeStep({ step: "reply" }), "Wrote a reply");
  assert.equal(
    ui.describeStep({ step: "reply_blocked", reason: "link" }),
    "Reply blocked: Link",
  );
  assert.equal(
    ui.describeStep({ step: "invalid", detail: "<b>x</b>" }),
    "Invalid step (ignored)",
  );
  assert.equal(ui.describeStep({ step: "tool", tool: "new_tool" }), "New tool");
});

test("labels, tones and store helpers", () => {
  assert.equal(ui.noteAuthorLabel("agent_ai"), "AI agent");
  assert.equal(ui.noteAuthorLabel("staff"), "Staff");
  assert.equal(ui.noteAuthorLabel("robot_x"), "Robot x");
  assert.equal(ui.toneFor("confirmed"), "human");
  assert.equal(ui.toneFor("failed"), "danger");
  assert.equal(ui.toneFor("whatever"), "neutral");
  assert.equal(ui.storeIsConnected(null), false);
  assert.equal(
    ui.storeIsConnected({ connected: false, kind: "shopify" }),
    false,
  );
  assert.equal(ui.storeIsConnected({ connected: true }), true);
  assert.equal(ui.storeIsConnected({ kind: "custom" }), true);
  assert.match(ui.storeCodeMessage("AUTH"), /refused/);
  assert.match(ui.storeCodeMessage("ODD"), /\(ODD\)/);
  assert.equal(ui.storeCodeMessage(null), "");
  assert.deepEqual(
    ui.AUTONOMY_OPTIONS.map((o) => o.value),
    ["shadow", "supervised", "autonomous"],
  );
});
