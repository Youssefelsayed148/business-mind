import { devices, type Project } from "@playwright/test";

const phone = (width: number, height: number) => ({
  ...devices["Pixel 7"],
  viewport: { width, height },
  screen: { width, height },
  hasTouch: true,
  isMobile: true,
  deviceScaleFactor: 2,
});

/** Two phone widths with touch, plus desktop for screenshots only (before/after). */
export const PROJECTS: Project[] = [
  { name: "phone-360", use: phone(360, 780) },
  { name: "phone-430", use: phone(430, 900) },
  {
    name: "desktop-1280",
    use: {
      ...devices["Desktop Chrome"],
      viewport: { width: 1280, height: 800 },
      deviceScaleFactor: 1,
    },
  },
];
