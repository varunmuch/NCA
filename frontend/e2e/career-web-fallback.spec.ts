import { expect, test, type Page } from "@playwright/test";

/**
 * Career web fallback (contract conditions 4 and 5): a draft page is labeled,
 * cited and kept apart. The API is stubbed, so no model or network is needed.
 */

const fact = (value: string, url = "https://www.bls.gov/ooh/x.htm") => ({
  value,
  source: "Bureau of Labor Statistics",
  url,
  fetched_at: "2026-11-17T10:00:00Z",
});

const draft = (full: boolean) => ({
  slug: "drone-cinematographer",
  title: "Drone Cinematographer",
  status: "draft",
  source_kind: "web_draft",
  label: "From web sources, not yet checked",
  note: "A school counselor hasn't checked this page yet. Use the links to see where each fact came from.",
  fields: {
    summary: fact("Drone cinematographers film video from the air."),
    tasks: [fact("Plan flights and shots.")],
    pay: full ? fact("$52,000 a year") : null,
    growth: full ? fact("About as fast as average") : null,
    education: full ? fact("High school diploma") : null,
  },
  sources: [{ title: "BLS page", url: "https://www.bls.gov/ooh/x.htm", fetched_at: "2026-11-17T10:00:00Z" }],
  missing: full ? [] : ["pay", "growth", "education"],
  missing_note: "We couldn't find a checked number for this yet.",
});

async function mockDraft(page: Page, full: boolean) {
  await page.route("**/api/cie/careers/draft/*", (route) => route.fulfill({ json: draft(full) }));
}

// The contract names 390 px and 1280 px; both run for every test, besides the configured projects.
for (const size of [{ width: 390, height: 844 }, { width: 1280, height: 800 }]) {
  test.describe(`at ${size.width}px`, () => {
    test.use({ viewport: size });
    registerTests();
  });
}

async function noSideScroll(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(wide).toBe(false);
}

function registerTests() {
  test("an official career page has no draft label", async ({ page }) => {
    await page.goto("/explore/graphic-designers");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText("From web sources, not yet checked")).toHaveCount(0);
  });

test("draft page shows the label, note, cited numbers and sources", async ({ page }) => {
  await mockDraft(page, true);
  await page.goto("/explore/draft/drone-cinematographer");

  await expect(page.getByText("From web sources, not yet checked")).toBeVisible();
  await expect(page.getByText(/A school counselor hasn't checked this page yet/)).toBeVisible();
  await expect(page.getByText("$52,000 a year")).toBeVisible();
  await expect(page.getByRole("link", { name: "BLS page" })).toHaveAttribute("href", /bls\.gov/);
  await expect(page.getByText(/fetched 2026-11-17/).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask my counselor" })).toBeVisible();
  await expect(page.getByRole("button", { name: /goal|save/i })).toHaveCount(0);
  await noSideScroll(page);
});

test("missing numbers show the plain line", async ({ page }) => {
  await mockDraft(page, false);
  await page.goto("/explore/draft/drone-cinematographer");

  await expect(page.getByText("We couldn't find a checked number for this yet.")).toHaveCount(3);
  await noSideScroll(page);
});

test("a rejected draft shows a friendly page", async ({ page }) => {
  await page.route("**/api/cie/careers/draft/*", (route) => route.fulfill({ status: 404, json: { detail: "Not found" } }));
  await page.goto("/explore/draft/gone");

  await expect(page.getByText("This page isn't available anymore")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to Explore" })).toHaveAttribute("href", "/explore");
});

test("chat shows the draft chip, not a career card", async ({ page }) => {
  const user = { id: 1, role: "user", content: "drone cinematographer", metadata: {}, created_at: null };
  const assistant = {
    id: 2,
    role: "assistant",
    content: "I found some web pages about that.",
    metadata: { open_career: { slug: "drone-cinematographer", title: "Drone Cinematographer", draft: true, href: "/explore/draft/drone-cinematographer" } },
    created_at: null,
  };
  const conversation_id = "00000000-0000-0000-0000-000000000001";
  const events: [string, unknown][] = [
    ["start", { conversation_id, user_message: user }],
    ["done", { conversation_id, user_message: user, assistant_message: assistant }],
  ];

  await page.route("**/api/cie/me/counselor/messages/stream", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(""),
    })
  );
  await page.goto("/counselor");
  const box = page.getByPlaceholder(/Ask anything/);
  await box.fill("drone cinematographer");
  await box.press("Enter");

  const chip = page.getByRole("link", { name: "Open the draft page (not yet checked)" });
  await expect(chip).toHaveAttribute("href", "/explore/draft/drone-cinematographer");
  await expect(page.getByRole("button", { name: "Build My Path" })).toHaveCount(0);
  await noSideScroll(page);
});
}
