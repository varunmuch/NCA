import { expect, test } from "@playwright/test";

/** Quick quiz (mocked API): keyboard-only at 390 px, 44 px targets, no drag, 3 matches, no transcript prompt. */

const questions = Array.from({ length: 8 }, (_, i) => ({
  id: `q${i + 1}`,
  prompt: `Question ${i + 1}?`,
  options: [
    { id: "a", label: `Option A${i + 1}` },
    { id: "b", label: `Option B${i + 1}` },
  ],
}));

const result = {
  matches: ["Registered Nurses", "Teachers", "Web Developers"].map((title, i) => ({
    slug: `career-${i}`,
    title,
    reasons: [{ text: `${title}: you chose "Option A1" (it fits helping), and you listed "biology" in your profile.`, signals: [{ kind: "quick_quiz", label: "Option A1" }, { kind: "profile", label: "biology" }] }],
  })),
  note: "These are ideas to check, not a test result.",
  links: [],
  taken_at: "2026-11-12T00:00:00Z",
};

test("finish by keyboard at 390 px, then see 3 matches with no transcript prompt", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Sets its own width.");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/cie/me/quick-quiz", async (route) => {
    if (route.request().method() === "POST") {
      await route.fulfill({ json: result });
    } else {
      await route.fulfill({ json: { questions, result: null } });
    }
  });
  await page.goto("/quick-quiz");

  await expect(page.getByRole("status")).toHaveText("1 of 8");

  for (const button of await page.locator("main button").all()) {
    const box = await button.boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(44);
  }
  expect(await page.locator('[draggable="true"]').count()).toBe(0);

  const first = page.getByRole("button", { name: "Option A1" });
  await first.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toHaveText("2 of 8");
  await page.getByRole("button", { name: "Back" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toHaveText("1 of 8");

  for (let i = 0; i < 8; i++) {
    await page.getByRole("button", { name: `Option A${i + 1}` }).focus();
    await page.keyboard.press("Enter");
  }

  await expect(page.getByRole("heading", { name: "3 careers to check out" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2 })).toHaveCount(3);
  await expect(page.getByText("not a test result")).toBeVisible();
  await expect(page.getByText(/transcript/i)).toHaveCount(0);
});
