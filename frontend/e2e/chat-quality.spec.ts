import { expect, test, type Page } from "@playwright/test";

/**
 * Chat quality (frontend side): clean markdown, at most 3 chips and 1 card,
 * hit areas of at least 44 px. The counselor reply is stubbed, so no model
 * is needed.
 */

const REPLY = [
  "Here is something to try this week:",
  "",
  "1. **Start your portfolio:**Even a few drawings help. Use tools like**Adobe Spark**or**Canva**to make them.",
  "2. **Explore software:** Try Blender.",
  "3. **Join a community:** Look for a club.",
  "4.",
  "",
  "Your next step: Take the interest quiz.",
  "Your next step: Take the interest quiz.",
].join("\n");

async function stubReply(page: Page, content: string, metadata: Record<string, unknown>) {
  await page.route("**/api/cie/me/counselor/messages/stream", async (route) => {
    const user = { id: 1, role: "user", content: "hi", metadata: {}, created_at: null };
    const assistant = { id: 2, role: "assistant", content, metadata, created_at: null };
    const start = { conversation_id: "00000000-0000-0000-0000-000000000001", user_message: user };
    const done = { conversation_id: start.conversation_id, user_message: user, assistant_message: assistant };

    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: `event: start\ndata: ${JSON.stringify(start)}\n\nevent: done\ndata: ${JSON.stringify(done)}\n\n`,
    });
  });
}

async function ask(page: Page) {
  await page.goto("/counselor");
  const box = page.getByPlaceholder(/Ask anything/);
  await box.fill("what should i do this week");
  await box.press("Enter");
}

test("a reply with a numbered list renders an ol, bold and spaces", async ({ page }) => {
  await stubReply(page, REPLY, {});
  await ask(page);

  const list = page.locator("ol").last();
  await expect(list.locator("li")).toHaveCount(3);
  await expect(list.locator("li strong").first()).toHaveText("Start your portfolio:");
  await expect(list.locator("li").first()).toContainText("portfolio: Even a few");
  await expect(list.locator("li").first()).toContainText("like Adobe Spark or Canva to make");
  await expect(page.getByText("Your next step:")).toHaveCount(1);
});

test("at most 3 chips and 1 card render, each chip at least 44 px tall", async ({ page }) => {
  await stubReply(page, "Here are some ideas.", {
    quick_replies: ["One", "Two", "Three", "Four", "Five", "Six"],
    career_suggestions: [
      { title: "Graphic Designers", slug: null, family: "arts", family_label: "Arts", why: "You like art." },
      { title: "Illustrators", slug: null, family: "arts", family_label: "Arts", why: "You like drawing." },
      { title: "Animators", slug: null, family: "arts", family_label: "Arts", why: "You like film." },
    ],
  });
  await ask(page);

  const chips = page.getByRole("button", { name: /^(One|Two|Three|Four|Five|Six)$/ });
  await expect(chips).toHaveCount(3);
  await expect(page.getByText("Graphic Designers")).toBeVisible();
  await expect(page.getByText("Illustrators")).toHaveCount(0);

  for (const chip of await chips.all()) {
    const box = await chip.boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(44);
  }
});
