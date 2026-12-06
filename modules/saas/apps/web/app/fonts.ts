import localFont from "next/font/local";

/**
 * Dashboard font (D.2): one self-hosted, Arabic-capable variable font.
 * Applied to the dashboard through the --font-dashboard CSS variable on <body>;
 * the widget frame keeps its own --font stack until Batch C is merged.
 *
 * Cairo (variable), Arabic + Latin, weight 200-1000. See app/fonts/README.md
 * for the source and the OFL licence beside the file. No external font
 * request is made.
 */
export const dashboardFont = localFont({
  src: "./fonts/dashboard-font.woff2",
  variable: "--font-dashboard",
  weight: "200 1000",
  display: "swap",
  preload: false,
  adjustFontFallback: false,
  fallback: [
    "ui-sans-serif",
    "system-ui",
    "-apple-system",
    "Segoe UI",
    "sans-serif",
  ],
});

/**
 * Latin display font of the Osiris design system (shared with ManyOsirisChat).
 * Applied through --font-latin; the body stack is `var(--font-latin), var(--font-dashboard)`
 * so Latin glyphs render in Inter Tight and Arabic glyphs fall through to Cairo.
 */
export const latinFont = localFont({
  src: "./fonts/inter-tight-latin.woff2",
  variable: "--font-latin",
  weight: "100 900",
  display: "swap",
  preload: true,
  adjustFontFallback: false,
});
