import { existsSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

import type { Reporter } from "@playwright/test/reporter";

import { RESULTS_FILE } from "./context";

/** After the run: summarise findings per check and per phone width into tests/mobile/summary.md. */
export default class SummaryReporter implements Reporter {
  onEnd(): void {
    if (!existsSync(RESULTS_FILE)) return;
    const rows = readFileSync(RESULTS_FILE, "utf-8")
      .split("\n")
      .filter(Boolean)
      .map((l) => JSON.parse(l) as { project: string; route: string; findings: { code: string; detail: string }[] });
    const count: Record<string, Record<string, number>> = {};
    const pages: Record<string, number> = {};
    for (const row of rows) {
      pages[row.project] = (pages[row.project] ?? 0) + 1;
      for (const f of row.findings) {
        count[row.project] ??= {};
        count[row.project][f.code] = (count[row.project][f.code] ?? 0) + 1;
      }
    }
    if (process.env.MOBILE_WRITE_BASELINE === "1") {
      // Replace the entries of the routes measured in this run; keep the others.
      const file = path.join(path.dirname(RESULTS_FILE), "..", "baseline.json");
      const base: Record<string, Record<string, number>> = existsSync(file)
        ? (JSON.parse(readFileSync(file, "utf-8")) as Record<string, Record<string, number>>)
        : {};
      for (const row of rows) {
        const key = `${row.project}|${row.route}`;
        delete base[key];
        if (row.findings.length === 0) continue;
        const entry: Record<string, number> = {};
        for (const f of row.findings) entry[f.code] = (entry[f.code] ?? 0) + 1;
        base[key] = entry;
      }
      const sorted = Object.fromEntries(Object.entries(base).sort(([a], [b]) => a.localeCompare(b)));
      writeFileSync(file, JSON.stringify(sorted, null, 2) + "\n");
      console.log("Wrote tests/mobile/baseline.json");
    }
    const lines = ["# Phone harness summary", ""];
    for (const [project, n] of Object.entries(pages)) {
      lines.push(`## ${project}: ${n} pages measured`);
      const c = count[project] ?? {};
      if (Object.keys(c).length === 0) lines.push("- no findings");
      for (const [code, k] of Object.entries(c)) lines.push(`- ${code}: ${k}`);
      lines.push("");
    }
    const file = path.join(path.dirname(RESULTS_FILE), "..", "summary.md");
    writeFileSync(file, lines.join("\n"));
    console.log("\n" + lines.join("\n"));
  }
}
