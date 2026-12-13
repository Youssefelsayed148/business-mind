/**
 * API client core for the native Business Mind Meta endpoints (Phase D).
 *
 * Every call goes through `api()` from lib/api.ts, so base URL, same-origin cookies,
 * the CSRF header on writes, the global sign-out on 401 and the error envelope are the
 * same as everywhere else. This file only adds the Meta path rules and typed failures.
 */
import { api, ApiError, type FieldError } from "../api";
import type { MetaAccount, MetaFailure } from "./types";

export interface MetaRequestInit {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
}

/** A failed Meta call: the API error plus the page state it maps to. */
export class MetaError extends ApiError {
  readonly failure: MetaFailure;
  constructor(
    failure: MetaFailure,
    code: string,
    status: number,
    message: string,
    requestId?: string,
    fieldErrors: FieldError[] = [],
    details?: Record<string, unknown>,
  ) {
    super(code, status, message, requestId, fieldErrors, details);
    this.name = "MetaError";
    this.failure = failure;
  }
}

function failureForStatus(status: number): MetaFailure {
  if (status === 401) return "session";
  if (status === 403) return "forbidden";
  if (status === 404) return "not_available";
  if (status === 0 || status >= 502) return "unavailable";
  return "error";
}

/** The page state for any thrown value (MetaError, ApiError or anything else). */
export function metaFailureKind(error: unknown): MetaFailure {
  if (error instanceof MetaError) return error.failure;
  if (error instanceof ApiError) return failureForStatus(error.status);
  return "error";
}

function clean(segment: string): string {
  return segment.replace(/^\/+/, "");
}

/** `tenants/{tenantId}/meta/{path}`, relative to `/api/v1/`. */
export function tenantMetaPath(tenantId: string, path: string): string {
  if (!tenantId) throw new Error("tenantMetaPath needs a tenant id.");
  return `tenants/${encodeURIComponent(tenantId)}/meta/${clean(path)}`;
}

/** `platform/meta/{path}` (staff routes), relative to `/api/v1/`. */
export function platformMetaPath(path: string): string {
  return `platform/meta/${clean(path)}`;
}

const META_PATH = /^(tenants\/[^/]+\/meta|platform\/meta)(\/|$)/;

/**
 * Call a native Meta route. `path` is relative to `/api/v1/` and must be a Meta path
 * (build it with `tenantMetaPath` or `platformMetaPath`); anything else is refused so
 * this client never becomes a second general-purpose fetcher.
 * Throws `MetaError` on every failure, including network failures (status 0).
 */
export async function metaFetch<T>(
  path: string,
  init: MetaRequestInit = {},
): Promise<T> {
  const relative = clean(path);
  if (!META_PATH.test(relative)) {
    throw new Error(`metaFetch only calls Meta routes, not "${relative}".`);
  }
  try {
    return await api<T>(relative, { method: init.method, body: init.body });
  } catch (caught: unknown) {
    if (caught instanceof ApiError) {
      throw new MetaError(
        failureForStatus(caught.status),
        caught.code,
        caught.status,
        caught.message,
        caught.requestId,
        caught.fieldErrors,
        caught.details,
      );
    }
    // fetch() rejects only when the request never got an answer.
    throw new MetaError(
      "unavailable",
      "NETWORK_ERROR",
      0,
      caught instanceof Error ? caught.message : "Network request failed.",
    );
  }
}

/** `GET /api/v1/tenants/{tenantId}/meta/accounts`: every Meta account of the tenant. */
export async function listMetaAccounts(
  tenantId: string,
): Promise<MetaAccount[]> {
  const result = await metaFetch<{ accounts: MetaAccount[] } | MetaAccount[]>(
    tenantMetaPath(tenantId, "accounts"),
  );
  // The route answers `{ accounts: [...] }`; a bare list is accepted too.
  return Array.isArray(result) ? result : (result?.accounts ?? []);
}
