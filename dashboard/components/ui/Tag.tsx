/*
 * Tag = a classification (keyword, type, source, category). Tinted like a status Badge but with no
 * status dot, so the eye can tell "what kind of thing" (tag) from "how it is doing" (badge dot).
 * Each kind of tag keeps one colour everywhere it appears.
 */
export type TagColor = "sky" | "brand" | "teal" | "indigo" | "amber" | "emerald" | "violet" | "red" | "neutral";

const colors: Record<TagColor, string> = {
  sky: "bg-sky-50 text-sky-700",
  brand: "bg-brand-50 text-brand-700",
  teal: "bg-teal-50 text-teal-700",
  indigo: "bg-indigo-50 text-indigo-700",
  amber: "bg-amber-50 text-amber-800",
  emerald: "bg-emerald-50 text-emerald-700",
  violet: "bg-violet-50 text-violet-700",
  red: "bg-red-50 text-red-700",
  neutral: "bg-surface-3 text-body",
};

export function Tag({ color = "neutral", children, className = "", dir }: { color?: TagColor; children: React.ReactNode; className?: string; dir?: "auto" }) {
  return (
    <span dir={dir} className={`inline-flex h-[22px] max-w-full items-center whitespace-nowrap rounded-md px-2 text-xs font-medium ${colors[color]} ${className}`}>
      {children}
    </span>
  );
}

/* One colour per kind of classification, used by every page. */
export const tagColorFor = {
  keyword: "sky" as TagColor,
  deliveryMode: (value?: string | null): TagColor => (value === "follow_prompt" || value === "follow_prompt_message" ? "indigo" : "teal"),
  messageType: (value?: string | null): TagColor =>
    value === "follow_prompt" ? "indigo" : value === "retry" ? "amber" : value === "ai_conversation" ? "brand" : "teal",
  source: (value?: string | null): TagColor => (value === "cold_dm" ? "amber" : "brand"),
  matchType: "neutral" as TagColor,
  templateCategory: (value?: string | null): TagColor => (value === "marketing" ? "violet" : value === "authentication" ? "indigo" : "teal"),
  eventCategory: (value?: string | null): TagColor => {
    switch ((value || "").toLowerCase()) {
      case "messaging":
        return "sky";
      case "campaign":
        return "brand";
      case "lead":
      case "leads":
        return "emerald";
      case "account":
        return "violet";
      case "webhook":
        return "indigo";
      default:
        return "neutral";
    }
  },
};
