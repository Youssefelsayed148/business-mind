import { expect, test } from "@playwright/test";

for (const [path, heading, otherPath] of [
  ["/privacy", "Privacy notice", "/terms"],
  ["/terms", "Terms of use", "/privacy"],
]) {
  test(`${path} is publicly readable without a staff session`, async ({
    page,
  }) => {
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    await expect(page).toHaveURL(path);
    await expect(
      page.getByRole("heading", { level: 1, name: heading }),
    ).toBeVisible();
    await expect(page.getByRole("main")).toContainText("through Meta");
    await expect(page.getByRole("main")).not.toContainText("The Osiris Labs");
    await expect(page.getByRole("main")).toContainText(
      "Osiris Labs Marketing Agency",
    );
    await expect(page.getByRole("link")).toHaveAttribute("href", otherPath);
  });
}

test("/data-deletion is publicly readable and explains both ways to ask", async ({
  page,
}) => {
  const response = await page.goto("/data-deletion");
  expect(response?.status()).toBe(200);
  await expect(page).toHaveURL("/data-deletion");
  await expect(
    page.getByRole("heading", { level: 1, name: "Data deletion" }),
  ).toBeVisible();
  await expect(page.getByRole("main")).toContainText(
    "Option A: remove Business Mind from Facebook or Instagram",
  );
  await expect(page.getByRole("main")).toContainText(
    "Option B: ask us by email",
  );
  await expect(page.getByRole("main")).toContainText("info@theosirislabs.com");
  await expect(page.getByRole("main")).not.toContainText("[");
  await expect(page).toHaveTitle(/Data deletion/);
});
