import { expect, test } from "@playwright/test";

/**
 * Career page summary tiles and phone accordions. Uses the real catalog
 * page for Graphic Designers (growth -1.7%, U.S. median $62,960, Florida $61,660).
 */

const PAGE = "/explore/graphic-designers";

test("tiles show pay for the U.S. and Florida, a down arrow with -1.7%, education, source and date", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Runs once.");
  await page.goto(PAGE);

  const tiles = page.getByTestId("career-tiles");
  await expect(tiles).toContainText("$62,960");
  await expect(tiles).toContainText("$61,660");
  await expect(tiles).toContainText("-1.7%");
  await expect(tiles.getByText("Jobs expected to shrink")).toBeAttached();
  await expect(tiles).toContainText("Bachelor's degree");
  await expect(tiles).toContainText(/as of [A-Z][a-z]+ \d{1,2}, \d{4}/);
  await expect(tiles).not.toContainText("growing");

  // Desktop: every section is open and the accordion buttons are hidden.
  await expect(page.getByRole("heading", { name: "Typical responsibilities" })).toBeVisible();
  for (const button of await page.locator("button[aria-controls][aria-expanded]").all()) await expect(button).toBeHidden();
});

test("on a phone the sections are accordions that work by keyboard", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Sets its own width.");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(PAGE, { waitUntil: "networkidle" });

  const buttons = page.locator("button[aria-controls][aria-expanded]");
  await expect(buttons.first()).toHaveAttribute("aria-expanded", "true");
  await expect(buttons.nth(1)).toHaveAttribute("aria-expanded", "false");

  const collapsed = await page.evaluate(() => document.documentElement.scrollHeight);

  const second = buttons.nth(1);
  await second.focus();
  await page.keyboard.press("Enter");
  await expect(second).toHaveAttribute("aria-expanded", "true");
  const panel = page.locator(`#${await second.getAttribute("aria-controls")}`);
  await expect(panel).toBeVisible();
  const opened = await page.evaluate(() => document.documentElement.scrollHeight);
  expect(opened).toBeGreaterThan(collapsed);

  await page.keyboard.press("Space");
  await expect(second).toHaveAttribute("aria-expanded", "false");
  await expect(panel).toBeHidden();

  // Collapsed, the page is shorter than with every section open.
  for (let index = 0; index < (await buttons.count()); index += 1) {
    if ((await buttons.nth(index).getAttribute("aria-expanded")) === "false") {
      await buttons.nth(index).click();
    }
  }
  const allOpen = await page.evaluate(() => document.documentElement.scrollHeight);
  expect(collapsed).toBeLessThan(allOpen);

  const box = await buttons.first().boundingBox();
  expect(box!.height).toBeGreaterThanOrEqual(44);
});
