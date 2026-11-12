import { expect, test, type Page } from "@playwright/test";

/**
 * Guided flow: Chat in the desktop navbar, quiz first, 3 matches to a goal in one tap,
 * one primary action on a career page, the same goal and step everywhere, one records invite.
 *
 * Pages that the server renders (Home, My Path, a career page) read the student's real data, which
 * the browser cannot mock. Tests that need a particular student say so with an env flag and skip
 * with a reason when it is not set:
 *   E2E_FRESH_STUDENT=1   onboarded, no goal, no quick-quiz result
 *   E2E_PLAN_STUDENT=1    has a goal and a plan, no transcript or resume uploaded
 * Tests that change the goal run once (desktop) and put it back.
 */

const MATCHES = ["Registered Nurses", "Teachers", "Web Developers"];
const questions = Array.from({ length: 8 }, (_, i) => ({
  id: `q${i + 1}`,
  prompt: `Question ${i + 1}?`,
  options: [
    { id: "a", label: `Option A${i + 1}` },
    { id: "b", label: `Option B${i + 1}` },
  ],
}));
const result = {
  matches: MATCHES.map((title, i) => ({
    slug: `career-${i}`,
    title,
    reasons: [{ text: `${title} fits what you picked.`, signals: [{ kind: "quick_quiz", label: "Option A1" }] }],
  })),
  note: "These are ideas to check, not a test result.",
  links: [],
  taken_at: "2026-11-12T00:00:00Z",
};

async function noSideScroll(page: Page, path: string) {
  await page.goto(path);
  await page.waitForLoadState("networkidle");
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
  expect(fits, `${path} scrolls sideways`).toBe(true);
}

async function showResult(page: Page) {
  await page.route("**/api/cie/me/quick-quiz", (route) => route.fulfill({ json: { questions, result } }));
}

async function resetGoal(page: Page) {
  await page.request.put("/api/cie/me/profile", { data: { career_aspiration: "", career_status: "exploring" } });
}

test("1. Chat is in the desktop left navbar and works by keyboard", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Desktop navbar.");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/explore");

  const nav = page.getByRole("navigation", { name: "Main" }).first();
  const chat = nav.getByRole("link", { name: "Chat" });
  await expect(chat).toBeVisible();
  const box = await chat.boundingBox();
  expect(box!.height).toBeGreaterThanOrEqual(44);
  expect(box!.width).toBeGreaterThanOrEqual(44);

  await chat.focus();
  await expect(chat).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/counselor$/);
  await expect(nav.getByRole("link", { name: "Chat" })).toHaveAttribute("aria-current", "page");
});

test("1. The phone tab bar still has the same five items", async ({ page }, info) => {
  test.skip(info.project.name !== "phone", "Phone tab bar.");
  await page.goto("/explore");
  const tabs = page.getByRole("navigation", { name: "Main" }).filter({ has: page.getByRole("link", { name: "Chat" }) });
  await expect(tabs.last().getByRole("link")).toHaveCount(5);
});

test("2. A new student's first Home card is the quick quiz", async ({ page }) => {
  test.skip(!process.env.E2E_FRESH_STUDENT, "Needs a student with no goal and no quiz result (E2E_FRESH_STUDENT=1).");
  await page.goto("/");

  const card = page.locator("section[aria-labelledby='next-step-title']");
  await expect(card.getByRole("heading", { level: 2 })).toHaveText("Find 3 careers in 2 minutes");
  await expect(card.getByRole("link", { name: /quiz|start|find/i }).first()).toHaveAttribute("href", "/quick-quiz");
  await expect(page.getByText("Upload your transcript")).toHaveCount(0);
});

test("2. The quick quiz is one tap from Explore", async ({ page }) => {
  await page.goto("/explore");
  const link = page.getByRole("link", { name: "Find 3 careers in 2 minutes" });
  await expect(link).toBeVisible();
  await expect(link).toHaveAttribute("href", "/quick-quiz");
});

test("2. The quick quiz is one tap from Home", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator('a[href="/quick-quiz"]').first()).toBeVisible();
});

test("3 and 5. Each of 3 matches has Make this my goal; one tap saves it and opens My Path; Home shows the goal", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Changes the account's goal; runs once.");
  await showResult(page);
  await page.goto("/quick-quiz");

  const buttons = page.getByRole("button", { name: "Make this my goal" });
  await expect(buttons).toHaveCount(3);
  for (const button of await buttons.all()) {
    expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }

  const saves: string[] = [];
  await page.route("**/api/cie/me/profile", async (route) => {
    if (route.request().method() === "PUT") {
      saves.push(route.request().postData() ?? "");
    }
    await route.continue();
  });
  expect(saves).toHaveLength(0); // nothing is saved before the tap

  await buttons.nth(1).focus();
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/plan(\/|\?)/);
  expect(saves).toHaveLength(1);
  expect(JSON.parse(saves[0]).career_aspiration).toBe("Teachers");
  if (page.url().includes("generate=1")) {
    expect(page.url()).toContain("goal=Teachers");
  }

  await page.goto("/");
  await expect(page.getByTestId("home-goal")).toContainText("Teachers");

  await resetGoal(page);
});

test("4. The career page has one goal-and-path action and no separate roadmap", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Changes the account's goal; runs once.");
  await page.goto("/explore/software-developers");

  await expect(page.getByRole("heading", { level: 1, name: "Software Developers" })).toBeVisible();
  await expect(page.getByText("Make my roadmap")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Make my roadmap" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Build My Path for this" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Make this my goal" })).toHaveCount(1);
  await expect(page.getByRole("link", { name: "Ask my counselor" })).toBeVisible();

  // Pay and growth are in the summary tiles only, not repeated in a facts card.
  await expect(page.getByTestId("career-tiles")).toBeVisible();
  await expect(page.getByText("Typical pay in the U.S.")).toHaveCount(0);

  const saves: string[] = [];
  await page.route("**/api/cie/me/profile", async (route) => {
    if (route.request().method() === "PUT") {
      saves.push(route.request().postData() ?? "");
    }
    await route.continue();
  });
  await page.getByRole("button", { name: "Make this my goal" }).click();

  await expect(page).toHaveURL(/\/plan(\/|\?)/);
  expect(saves).toHaveLength(1);
  expect(JSON.parse(saves[0]).career_aspiration).toBe("Software Developers");

  await resetGoal(page);
});

test("6. This week's step is the same on My Path and Home", async ({ page }) => {
  test.skip(!process.env.E2E_PLAN_STUDENT, "Needs a student with a goal and a plan (E2E_PLAN_STUDENT=1).");
  await page.goto("/");
  const home = (await page.locator("#next-step-title").textContent())?.trim();
  expect(home).toBeTruthy();

  await page.goto("/plan");
  const section = page.locator("section[aria-labelledby='week-step-title']");
  await expect(section.getByRole("heading", { name: "This week's step" })).toBeVisible();
  await expect(section).toContainText(home!);
});

test("7. My Path shows one records invite that links to the upload page", async ({ page }) => {
  test.skip(!process.env.E2E_PLAN_STUDENT, "Needs a goal-set student with no documents (E2E_PLAN_STUDENT=1).");
  await page.goto("/plan");

  const invite = page.getByTestId("records-invite");
  await expect(invite).toHaveCount(1);
  await expect(invite).toContainText("so suggestions fit you");
  await expect(invite.getByRole("link")).toHaveAttribute("href", "/profile?tab=documents");
});

test("7. A chat reply can carry one records invite card", async ({ page }) => {
  await page.route("**/api/cie/me/counselor/messages/stream", async (route) => {
    const user = { id: 1, role: "user", content: "hi", metadata: {}, created_at: null };
    const metadata = {
      records_invite: { missing: ["transcript", "resume"], href: "/profile?tab=documents" },
      career_suggestions: [],
    };
    const assistant = { id: 2, role: "assistant", content: "Good start.", metadata, created_at: null };
    const start = { conversation_id: "00000000-0000-0000-0000-000000000001", user_message: user };
    const done = { conversation_id: start.conversation_id, user_message: user, assistant_message: assistant };

    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: `event: start\ndata: ${JSON.stringify(start)}\n\nevent: done\ndata: ${JSON.stringify(done)}\n\n`,
    });
  });

  await page.goto("/counselor");
  const box = page.getByPlaceholder(/Ask anything/);
  await box.fill("hello");
  await box.press("Enter");

  const invite = page.getByTestId("records-invite");
  await expect(invite).toHaveCount(1);
  await expect(invite).toContainText("Add your transcript and resume so suggestions fit you");
  await expect(invite.getByRole("link")).toHaveAttribute("href", "/profile?tab=documents");
  expect((await invite.getByRole("link").boundingBox())!.height).toBeGreaterThanOrEqual(44);
});

test("8. No sideways scroll at 390 px", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Sets its own width.");
  await page.setViewportSize({ width: 390, height: 844 });
  await showResult(page);

  for (const path of ["/", "/quick-quiz", "/explore", "/explore/software-developers", "/plan", "/counselor"]) {
    await noSideScroll(page, path);
  }
});
