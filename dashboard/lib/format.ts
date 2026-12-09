/*
 * One date format across the app: "Nov 18, 2026, 12:38 AM" (no seconds). Year is dropped for
 * dates in the current year to keep tables short: "Nov 18, 12:38 AM".
 */
export function formatDateTime(value?: string | number | Date | null, fallback = "Not available"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return fallback;
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    ...(sameYear ? {} : { year: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

export function formatDate(value?: string | number | Date | null, fallback = "Not available"): string {
  if (value === null || value === undefined || value === "") return fallback;
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return fallback;
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

/* "BUSINESS" / "media_creator" -> "Business" / "Media creator" */
export function humanize(value?: string | null, fallback = ""): string {
  if (!value) return fallback;
  const text = value.replaceAll("_", " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}
