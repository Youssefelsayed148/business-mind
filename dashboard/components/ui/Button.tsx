import type { ButtonHTMLAttributes } from "react";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost" | "edit" | "pause" | "activate" | "archive" | "stats";
  size?: "sm" | "md" | "lg";
};

const sizes = {
  sm: "h-8 px-3 text-[13px] rounded-md",
  md: "h-9 px-3.5 text-[13.5px] rounded-md",
  lg: "h-10 px-4 text-[14px] rounded-lg",
};

/*
 * Flat buttons, Osiris style: solid blue primary, hairline-bordered secondary, no shadows.
 * Row actions (edit/pause/activate/archive/stats) are all quiet outline buttons with a
 * colored label, so a table of actions stays calm and the one primary action stands out.
 */
const outline = "border-line-strong bg-white hover:bg-surface-3 focus-visible:ring-brand-600/20 disabled:hover:bg-white";

const variants = {
  primary: "border-brand-600 bg-brand-600 text-white hover:border-accentHover hover:bg-accentHover focus-visible:ring-brand-600/25 disabled:hover:bg-brand-600",
  secondary: `${outline} text-ink`,
  danger: "border-danger bg-danger text-white hover:bg-red-600 hover:border-red-600 focus-visible:ring-danger/25 disabled:hover:bg-danger",
  ghost: "border-transparent bg-transparent text-muted hover:bg-ink/[0.04] hover:text-ink focus-visible:ring-brand-600/20",
  edit: `${outline} text-brand-700`,
  pause: `${outline} text-ink`,
  activate: `${outline} text-emerald-700`,
  archive: `${outline} text-red-600`,
  stats: `${outline} text-ink`,
};

/*
 * Tailwind cannot tell which of two conflicting classes wins (h-8 vs h-11 is decided by CSS order,
 * not by order in the string), so a height / radius / padding / text size passed in className
 * replaces the size preset instead of competing with it.
 */
function sizeClasses(size: keyof typeof sizes, className: string) {
  const has = (re: RegExp) => re.test(className);
  return sizes[size]
    .split(" ")
    .filter((c) => {
      if (c.startsWith("h-")) return !has(/(^|\s)h-/);
      if (c.startsWith("px-")) return !has(/(^|\s)px-/);
      if (c.startsWith("text-")) return !has(/(^|\s)text-(xs|sm|base|\[)/);
      if (c.startsWith("rounded")) return !has(/(^|\s)rounded/);
      return true;
    })
    .join(" ");
}

export function Button({ className = "", variant = "primary", size = "sm", ...props }: Props) {
  return (
    <button
      className={`inline-flex select-none items-center justify-center gap-1.5 whitespace-nowrap border font-medium leading-none transition-colors duration-100 focus-visible:outline-none focus-visible:ring-4 disabled:cursor-not-allowed disabled:opacity-50 [&_svg]:h-[15px] [&_svg]:w-[15px] ${sizeClasses(size, className)} ${variants[variant]} ${className}`}
      {...props}
    />
  );
}
