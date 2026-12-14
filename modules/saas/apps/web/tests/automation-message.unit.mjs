/* Unit tests for the comment automation helpers (lib/automation-message.ts). */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import Module from "node:module";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const filename = fileURLToPath(
  new URL("../lib/automation-message.ts", import.meta.url),
);
const compiled = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;
const mod = new Module(filename);
mod.filename = filename;
mod.paths = Module._nodeModulePaths(path.dirname(filename));
mod._compile(compiled, filename);
const {
  commentTriggerSummary,
  parseKeywords,
  previewMessage,
  unknownVariables,
  usesVariable,
} = mod.exports;

test("keywords: trimmed, split on Latin and Arabic commas, no repeats", () => {
  assert.deepEqual(parseKeywords(" price, Menu ،سعر, PRICE,, "), [
    "price",
    "Menu",
    "سعر",
  ]);
  assert.deepEqual(parseKeywords(""), []);
});

test("message preview fills the placeholders like the server", () => {
  const values = { username: "mona", keyword: "price", link: "" };
  assert.equal(
    previewMessage("Hi {{ username }}, {keyword}: {{link}}", values),
    "Hi mona, price:",
  );
  assert.deepEqual(unknownVariables("{{name}} {{username}} {name}"), ["name"]);
  assert.equal(usesVariable("see {{link}}", "link"), true);
  assert.equal(usesVariable("see link", "link"), false);
});

test("trigger summary names the match rule and the keywords", () => {
  assert.equal(
    commentTriggerSummary("contains", ["price", "cost"]),
    "When a comment contains “price” or “cost”, send a private message.",
  );
  assert.equal(
    commentTriggerSummary("exact", ["a", "b", "c"]),
    "When a comment is exactly “a”, “b” or “c”, send a private message.",
  );
  assert.equal(
    commentTriggerSummary("contains", []),
    "No keywords yet, so no comment starts it.",
  );
});
