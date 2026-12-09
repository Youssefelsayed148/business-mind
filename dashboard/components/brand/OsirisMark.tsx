import { useId } from "react";

/*
 * The "O" glyph from the Osiris Labs wordmark (same crop the Osiris site uses for its favicon/nav).
 * tone="gradient" is the logo's white -> sky gradient for dark surfaces;
 * tone="brand" fills it with Osiris blue for light surfaces; tone="current" inherits text color.
 *
 * bot: turns the same glyph into the product mascot. Two eyes sit in the O's counter and blink,
 * and the O's small top-right square becomes a hand that waves "hi" (keyframes in globals.css).
 */
const BODY_A = "M24.96 15.52h14.11V.11H24.96C11.18.11 0 11.28 0 25.07v29.62h15.41V25.07c0-5.32 4.34-9.55 9.55-9.55Z";
const HAND = "M39.17 15.52h15.41v15.41H39.17z";
const BODY_B = "M69.99 31.03H54.58v14.11c0 5.32-4.34 9.55-9.55 9.55H15.41V70.1h29.62c13.78 0 24.96-11.18 24.96-24.96V31.03Z";

export function OsirisMark({
  className = "h-6 w-6",
  tone = "gradient",
  bot = false,
}: {
  className?: string;
  tone?: "gradient" | "brand" | "current";
  bot?: boolean;
}) {
  const id = useId().replace(/:/g, "");
  const fill = tone === "gradient" ? `url(#osiris-${id})` : tone === "brand" ? "#1F5EFF" : "currentColor";
  return (
    <svg viewBox="0 0 70.1 70.1" className={`${bot ? "osiris-bot" : ""} ${className}`} aria-hidden="true" xmlns="http://www.w3.org/2000/svg" overflow="visible">
      {tone === "gradient" ? (
        <defs>
          <linearGradient id={`osiris-${id}`} x1="0" y1="70" x2="70" y2="0" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#FFFFFF" />
            <stop offset="1" stopColor="#6AC8FF" />
          </linearGradient>
        </defs>
      ) : null}
      <g fill={fill} className={bot ? "bot-body" : undefined}>
        <path d={BODY_A} />
        <path d={BODY_B} />
        <path d={HAND} className={bot ? "bot-hand" : undefined} />
        {bot ? (
          <>
            <rect className="bot-eye" x="23" y="31.5" width="7.5" height="12" rx="3.75" />
            <rect className="bot-eye" x="37" y="31.5" width="7.5" height="12" rx="3.75" />
          </>
        ) : null}
      </g>
    </svg>
  );
}

/* The animated bot mark on a graphite tile: sidebar, mobile bar, login, loading screen. */
export function OsirisLogoTile({ size = "md", animated = true }: { size?: "sm" | "md" | "lg"; animated?: boolean }) {
  const box = { sm: "h-8 w-8 rounded-lg", md: "h-9 w-9 rounded-[10px]", lg: "h-12 w-12 rounded-xl" }[size];
  const mark = { sm: "h-[19px] w-[19px]", md: "h-[21px] w-[21px]", lg: "h-7 w-7" }[size];
  return (
    <span className={`osiris-tile group inline-flex shrink-0 items-center justify-center bg-[#141414] ${box}`}>
      <OsirisMark className={mark} bot={animated} />
    </span>
  );
}
