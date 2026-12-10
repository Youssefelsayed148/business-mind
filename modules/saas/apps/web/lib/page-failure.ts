/**
 * The failure kinds every page shows (docs/PHASE-4-PLAN.md 12.6). Pure, so the unit tests can
 * load it. D8: moved here from the removed Many proxy client, unchanged in meaning; it now
 * reads only Business Mind's own `ApiError`.
 */
import { ApiError } from "./api";

export type PageFailure =
  | "forbidden" // the role cannot do this (the API said 403)
  | "not_available" // the feature is off or the thing does not exist (404)
  | "unavailable" // the service did not answer (502, 503, 504)
  | "session" // signed out (401)
  | "error"; // anything else

/** Pure: what kind of failure is this? */
export function pageFailureKind(error: unknown): PageFailure {
  if (!(error instanceof ApiError)) return "error";
  if (error.status === 401) return "session";
  if (error.status === 403) return "forbidden";
  if (error.status === 404) return "not_available";
  if (error.status === 502 || error.status === 503 || error.status === 504) {
    return "unavailable";
  }
  return "error";
}

/** Plain words for each kind; never a raw status code. */
export const PAGE_FAILURE_MESSAGE: Record<PageFailure, string> = {
  forbidden: "Your role cannot open this page.",
  not_available: "This page is not available yet.",
  unavailable: "The channel service is not available right now. Try again.",
  session: "Your session has ended. Sign in again.",
  error: "Something went wrong. Try again.",
};
