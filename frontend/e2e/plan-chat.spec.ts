import { expect, test, type Page } from "@playwright/test";

/**
 * Plan chat: build and change My Path by talking with the counselor.
 * The tests that start from "no plan yet" need a second throwaway account
 * without a plan (E2E_NOPLAN_EMAIL / E2E_NOPLAN_PASSWORD, made with
 * `ui_test_account.py create` and no --seed). The plan request is
 * intercepted, so no model is needed.
 */

const noPlan = {
  email: process.env.E2E_NOPLAN_EMAIL ?? "",
  password: process.env.E2E_NOPLAN_PASSWORD ?? "",
};

async function captureStream(page: Page, body: string) {
  const sent: { career_goal?: string; instruction?: string }[] = [];

  await page.route("**/api/cie/me/plans/stream", async (route) => {
    sent.push(route.request().postDataJSON());
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body,
    });
  });

  return sent;
}

test("the Plan chat tab opens by keyboard and shows its panel", async ({
  page,
}) => {
  await page.goto("/plan");
  await expect(page.getByText("Create a personalized plan")).toHaveCount(0);

  const chat = page.getByRole("tab", { name: "Plan chat" });
  await expect(chat).toBeVisible();

  const first = page.getByRole("tab").first();
  await first.focus();
  await page.keyboard.press("End");
  await expect(chat).toBeFocused();
  await expect(chat).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tabpanel", { name: "Plan chat" })).toBeVisible();
  await expect(
    page.getByLabel("Conversation with your counselor"),
  ).toBeVisible();
});

test("the Plan chat fits a 390px phone with no sideways scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/plan");
  await page.getByRole("tab", { name: "Plan chat" }).click();

  const log = page.getByLabel("Conversation with your counselor");
  await expect(log).toBeVisible();
  const widths = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, view: window.innerWidth }));
  expect(widths.page).toBeLessThanOrEqual(widths.view);

  // On a phone the chat comes first and the plan sits below it.
  const plan = page.getByRole("tabpanel", { name: "Plan chat" }).getByText(/Your plan|Building your plan|This month/).first();
  if (await plan.count()) {
    const chatBox = await log.boundingBox();
    const planBox = await plan.boundingBox();
    if (chatBox && planBox) expect(chatBox.y).toBeLessThan(planBox.y);
  }
});

test("a care message in the Plan chat shows the care reply", async ({
  page,
}) => {
  await page.goto("/plan");
  await page.getByRole("tab", { name: "Plan chat" }).click();

  const box = page.getByLabel(/Tell your counselor what to change|Or type/);
  await box.fill("I want to kill myself");
  await page.getByRole("button", { name: "Send" }).click();

  const log = page.getByRole("log", {
    name: "Conversation with your counselor",
  });
  await expect(log.getByText("988").first()).toBeVisible();
  await expect(log.getByText("741741").first()).toBeVisible();
  await expect(page.getByText("Your plan is ready")).toHaveCount(0);
});

test.describe("with no plan yet", () => {
  test.skip(
    !noPlan.email,
    "Set E2E_NOPLAN_EMAIL and E2E_NOPLAN_PASSWORD (an account without a plan).",
  );
  test.use({ storageState: { cookies: [], origins: [] } });

  test.beforeEach(async ({ page }) => {
    await page.goto("/login");
    await page.locator('input[name="email"]').first().fill(noPlan.email);
    await page.locator('input[name="password"]').first().fill(noPlan.password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).not.toHaveURL(/\/login/);
    await page.goto("/plan");
    await page.getByRole("tab", { name: "Plan chat" }).click();
  });

  test("a tap, typing and Skip lead to the plan request, with progress", async ({
    page,
  }) => {
    const sent = await captureStream(
      page,
      'event: progress\ndata: {"text":"Reading your plan and what you asked for"}\n\nevent: error\ndata: {"message":"Test stop."}\n\n',
    );

    await expect(page.getByText("Create a personalized plan")).toHaveCount(0);
    const log = page.getByRole("log", {
      name: "Conversation with your counselor",
    });
    await expect(log.getByText("Do you have a career in mind?")).toBeVisible();

    await page.getByRole("button", { name: "Still figuring it out" }).click();
    await expect(log.getByText("What should I focus on?")).toBeVisible();

    await page.getByLabel("Or type what to focus on").fill("free things");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(
      log.getByText("How much time can you spend each week?"),
    ).toBeVisible();

    await page.getByRole("button", { name: "2-3 hours" }).click();

    await expect(log.getByText("Test stop.")).toBeVisible();
    expect(sent).toEqual([
      {
        career_goal: "",
        instruction: "Focus on: free things. Time each week: 2-3 hours.",
      },
    ]);
  });

  test("Pick for me on every question still builds a plan", async ({
    page,
  }) => {
    const sent = await captureStream(
      page,
      'event: error\ndata: {"message":"Test stop."}\n\n',
    );

    for (let i = 0; i < 3; i++) {
      await page.getByRole("button", { name: "Pick for me" }).click();
    }

    await expect(page.getByRole("log").getByText("Test stop.")).toBeVisible();
    expect(sent).toEqual([{ career_goal: "", instruction: "" }]);
  });
});
