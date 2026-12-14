/**
 * Plain helpers for comment automations: keyword input, the private message preview and the
 * one-line description of a trigger. The preview follows the server's template rules
 * (apps/api/app/meta/automations/matching.py); the server stays the one that decides.
 */

/** Placeholders offered in the form. */
export const MESSAGE_VARIABLES = ["username", "keyword", "link"] as const;

const ALLOWED = new Set([
  "username",
  "campaign_name",
  "keyword",
  "link",
  "media_url",
]);
const VARIABLE = /\{\{\s*(\w+)\s*\}\}|\{(\w+)\}/g;

/** Keywords typed in one box, separated by commas (Latin or Arabic), without repeats. */
export function parseKeywords(value: string): string[] {
  const seen = new Set<string>();
  const keywords: string[] = [];
  for (const part of value.split(/[,،]/)) {
    const keyword = part.trim();
    const key = keyword.toLowerCase();
    if (!keyword || seen.has(key)) continue;
    seen.add(key);
    keywords.push(keyword);
  }
  return keywords;
}

/** Placeholders the server would refuse. */
export function unknownVariables(template: string): string[] {
  const names = [...template.matchAll(VARIABLE)].map((m) => m[1] ?? m[2]);
  return [...new Set(names.filter((name) => !ALLOWED.has(name)))];
}

export function usesVariable(template: string, name: string): boolean {
  return [...template.matchAll(VARIABLE)].some((m) => (m[1] ?? m[2]) === name);
}

/** The message with its placeholders filled from example values. */
export function previewMessage(
  template: string,
  values: Record<string, string>,
): string {
  return template
    .replace(VARIABLE, (_, double: string, single: string) => {
      return values[double ?? single] ?? "";
    })
    .trim();
}

const MATCH_WORDS: Record<string, string> = {
  contains: "a comment contains",
  exact: "a comment is exactly",
  starts_with: "a comment starts with",
};

/** "When a comment contains “price” or “cost”, send a private message." */
export function commentTriggerSummary(
  matchType: string,
  keywords: string[],
): string {
  if (keywords.length === 0)
    return "No keywords yet, so no comment starts it.";
  const quoted = keywords.map((keyword) => `“${keyword}”`);
  const last = quoted.pop()!;
  const list = quoted.length ? `${quoted.join(", ")} or ${last}` : last;
  return `When ${MATCH_WORDS[matchType] ?? MATCH_WORDS.contains} ${list}, send a private message.`;
}
