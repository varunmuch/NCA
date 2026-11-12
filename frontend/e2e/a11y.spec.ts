import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { open } from "./helpers";

/**
 * Accessibility scan of the four main pages (WCAG A and AA rules) using the
 * signed-in session from auth.setup.ts. Serious and critical problems fail.
 */
const pages = [
  { name: "Home", path: "/" },
  { name: "Explore", path: "/explore" },
  { name: "Career page", path: "/explore/graphic-designers" },
  { name: "My Path", path: "/plan" },
  { name: "Profile", path: "/profile" },
  { name: "Quick quiz", path: "/quick-quiz" },
];

for (const { name, path } of pages) {
  test(`${name} has no serious accessibility problems`, async ({ page }) => {
    await open(page, path);
    await page.waitForLoadState("networkidle");

    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    const serious = results.violations.filter((item) => item.impact === "serious" || item.impact === "critical");

    expect(serious.map((item) => `${item.id}: ${item.help} (${item.nodes.length})`)).toEqual([]);
  });
}

test("My Path with the Plan chat tab open has no serious accessibility problems", async ({ page }) => {
  await open(page, "/plan");
  await page.getByRole("tab", { name: "Plan chat" }).click();
  await page.waitForLoadState("networkidle");

  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const serious = results.violations.filter((item) => item.impact === "serious" || item.impact === "critical");

  expect(serious.map((item) => `${item.id}: ${item.help} (${item.nodes.length})`)).toEqual([]);
});

test("the empty Compare page has exactly one h1", async ({ page }) => {
  await open(page, "/explore/compare");
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
});
