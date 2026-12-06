import { expect, test } from "@playwright/test";
test("foundation renders with no browser errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const response = await page.goto("/");
  expect(response?.status()).toBe(200);
  // The root redirects to sign-in.
  await expect(page).toHaveTitle("Sign in · Business Mind");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in");
  expect(errors).toEqual([]);
});
