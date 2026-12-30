import { readFileSync } from "node:fs";
import path from "node:path";

export const STATE_DIR = path.join(process.cwd(), "tests", "mobile", ".state");
export const SEED_FILE = path.join(STATE_DIR, "seed.json");
export const API_URL = `http://127.0.0.1:${process.env.E2E_API_PORT ?? "8000"}`;
export const SCREEN_DIR = path.join(process.cwd(), "tests", "mobile", "screens");
export const RESULTS_FILE = path.join(STATE_DIR, "results.jsonl");

export type Role = "public" | "owner" | "viewer" | "editor" | "staff";

/** Everything the seed script wrote (ids of the seeded rows). */
export interface Seed {
  password: string;
  emails: Record<"staff" | "owner" | "viewer" | "editor", string>;
  tenant_id: string;
  bot_id: string;
  locator: string | null;
  invite_link: string;
  contact_ids: string[];
  conversation_ids: string[];
  accounts: { id: string; platform: string; connection_id: string; external_id: string }[];
  [key: string]: unknown;
}

export function loadSeed(): Seed {
  return JSON.parse(readFileSync(SEED_FILE, "utf-8")) as Seed;
}

export function statePath(role: Exclude<Role, "public">): string {
  return path.join(STATE_DIR, `${role}.json`);
}
