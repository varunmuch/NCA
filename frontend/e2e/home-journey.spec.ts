import { expect, test } from "@playwright/test";

/**
 * The career-path scene on Home: a road with "You are here" on desktop, a real list on phones,
 * the finished scene under reduced motion, and no sideways scroll.
 */

async function noSidewaysScroll(page: import("@playwright/test").Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

test("desktop shows the road scene with a You are here marker", async ({ page }, info) => {
  test.skip(info.project.name === "phone", "Desktop layout.");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");

  const scene = page.getByRole("img", { name: /^Career path:/ });
  await scene.scrollIntoViewIfNeeded();
  await expect(scene).toBeVisible();
  await expect(scene.getByText("You are here")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("link", { name: "See the whole path" })).toHaveAttribute("href", "/plan");
  await expect(page.getByRole("button", { name: "Pause animation" })).toBeVisible();
  await noSidewaysScroll(page);
});

test("phones show the path as a list with no sideways scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");

  const list = page.getByTestId("journey-list");
  await list.scrollIntoViewIfNeeded();
  await expect(list).toBeVisible();
  await expect(list.getByRole("listitem")).toHaveCount(6);
  await expect(list.getByText("You are here")).toBeVisible({ timeout: 10_000 });
  await noSidewaysScroll(page);
});

test("reduced motion shows the final state with no motion controls", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");

  const scene = page.getByRole("img", { name: /^Career path:/ });
  await scene.scrollIntoViewIfNeeded();
  await expect(scene.getByText("You are here")).toBeVisible();
  await expect(page.getByRole("button", { name: "Pause animation" })).toHaveCount(0);
  await expect(scene.locator(".journey-pin")).toHaveCSS("opacity", "1");
  await expect(scene.locator(".journey-station").first()).toHaveCSS("opacity", "1");
});
