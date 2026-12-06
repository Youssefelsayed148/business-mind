import { useId } from "react";

/**
 * Business Mind mark: a bot face on the Osiris "O" glyph (placeholder until a Business Mind logo is supplied).
 * ManyOsirisChat's bot is solid blue with tall pill eyes and waves its top-right square.
 * This one keeps the letter untouched, fills it blue-to-sky, gives it square eyes (the
 * same pixel as the letter's square) and makes that top-right square come alive: every few
 * seconds it pops up, flips and lands back in place while the eyes glance at it, then blink. the
 * animation lives in globals.css (.bot-mark) and stops for prefers-reduced-motion.
 * tone="light" is for dark or blue surfaces.
 */
const ARC_TOP =
  "M24.96 15.52h14.11V.11H24.96C11.18.11 0 11.28 0 25.07v29.62h15.41V25.07c0-5.32 4.34-9.55 9.55-9.55Z";
const ARC_BOTTOM =
  "M69.99 31.03H54.58v14.11c0 5.32-4.34 9.55-9.55 9.55H15.41V70.1h29.62c13.78 0 24.96-11.18 24.96-24.96V31.03Z";
const SQUARE = "M39.17 15.52h15.41v15.41H39.17z";

export function BotMark({
  size = 28,
  animated = true,
  tone = "brand",
}: {
  size?: number;
  animated?: boolean;
  tone?: "brand" | "light";
}) {
  const light = tone === "light";
  const id = useId().replace(/:/g, "");
  return (
    <svg
      className={animated ? "bot-mark is-animated" : "bot-mark"}
      viewBox="0 0 70.1 70.1"
      width={size}
      height={size}
      aria-hidden="true"
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <linearGradient
          id={`bm-${id}`}
          x1="0"
          y1="70"
          x2="70"
          y2="0"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor={light ? "#FFFFFF" : "#1F5EFF"} />
          <stop offset="1" stopColor="#6AC8FF" />
        </linearGradient>
      </defs>
      <g fill={`url(#bm-${id})`}>
        <path d={ARC_TOP} />
        <path d={ARC_BOTTOM} />
        <path className="bot-mark-light" d={SQUARE} />
      </g>
      <g fill={light ? "#FFFFFF" : "#1F5EFF"}>
        <rect
          className="bot-mark-eye"
          x="23.6"
          y="30.6"
          width="8.8"
          height="8.8"
          rx="1.4"
        />
        <rect
          className="bot-mark-eye"
          x="37.7"
          y="30.6"
          width="8.8"
          height="8.8"
          rx="1.4"
        />
      </g>
    </svg>
  );
}
