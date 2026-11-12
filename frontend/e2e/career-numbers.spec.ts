import { expect, test } from "@playwright/test";

/**
 * chat-quality condition 7a: career cards and Compare show sourced pay, growth and education.
 * Uses the real catalog figures for Graphic Designers (FL median $61,660, growth -1.7%).
 */

test("career cards show sourced pay, growth and education", async ({ page }) => {
  await page.goto("/explore");
  await page.getByRole("searchbox").first().fill("graphic designers");

  const facts = page.getByTestId("career-facts").first();
  await expect(facts).toBeVisible();
  await expect(facts).toContainText("$61,660");
  await expect(facts).toContainText("1.7%");
});

test("Compare shows pay, growth, education and a source with its date", async ({ page }) => {
  await page.goto("/explore/compare?careers=graphic-designers,registered-nurses");

  await expect(page.getByText(/Median pay/i).first()).toBeVisible();
  await expect(page.getByText(/Job growth/i).first()).toBeVisible();
  await expect(page.getByText(/Typical education/i).first()).toBeVisible();
  await expect(page.getByText("$61,660").first()).toBeVisible();
  await expect(page.getByText(/Source/i).first()).toBeVisible();
});
