import { cn } from "cn";

import { buttonVariants } from "@/components/ui/button";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "icon";

const SHADCN_VARIANT = {
  primary: "default",
  secondary: "outline",
  ghost: "ghost",
  danger: "destructive",
  icon: "outline",
} as const;

/** shadcn button look for `LinkButton`, so every link that acts as a button matches. */
export function linkButtonClass(variant: Variant, size: "sm" | "md"): string {
  return cn(
    buttonVariants({
      variant: SHADCN_VARIANT[variant],
      size:
        variant === "icon"
          ? size === "sm"
            ? "icon-sm"
            : "icon"
          : size === "sm"
            ? "sm"
            : "default",
    }),
    "no-underline hover:no-underline",
    // The label is one span: keep an icon inside it level with the text.
    "[&>span]:inline-flex [&>span]:items-center [&>span]:gap-1.5",
    variant === "primary" && "hover:text-primary-foreground",
    variant === "secondary" && "text-foreground",
    variant === "ghost" && "text-[var(--accent)] hover:text-[var(--accent)]",
  );
}
