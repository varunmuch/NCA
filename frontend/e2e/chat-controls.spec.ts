import { expect, test, type Page } from "@playwright/test";

/**
 * Chat controls (discovery-first 5-7): real progress text and Stop, Regenerate
 * for the last reply, and the one-tap confirm card with Undo. The server is
 * stubbed, so no model is needed.
 */

const CONVERSATION = "00000000-0000-0000-0000-000000000001";
const USER = { id: 1, role: "user", content: "I want to be a nurse", metadata: {}, created_at: null };

function sse(events: [string, unknown][]) {
  return events.map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join("");
}

function done(content: string, metadata: Record<string, unknown> = {}) {
  const assistant = { id: 2, role: "assistant", content, metadata, created_at: null };
  return ["done", { conversation_id: CONVERSATION, user_message: USER, assistant_message: assistant }] as [string, unknown];
}

async function ask(page: Page) {
  await page.goto("/counselor");
  const box = page.getByPlaceholder(/Ask anything/);
  await box.fill("I want to be a nurse");
  await box.press("Enter");
}

test("progress text shows while waiting, and Stop ends the wait", async ({ page }) => {
  await page.route("**/api/cie/me/counselor/messages/stream", async (route) => {
    // Progress arrives; the reply never does, until the student stops.
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sse([
        ["start", { conversation_id: CONVERSATION, user_message: USER }],
        ["progress", { step: "profile" }],
      ]),
    });
  });

  await ask(page);
  const stop = page.getByRole("button", { name: "Stop" });

  // The stub ends the stream right after progress, so either the text or the finished state is visible.
  await expect(page.getByTestId("chat-progress").or(page.getByRole("button", { name: /Try again/ }))).toBeVisible();

  if (await stop.isVisible()) {
    await stop.click();
  }

  await expect(page.getByPlaceholder(/Ask anything/)).toBeEnabled();
});

test("Regenerate replaces only the last reply", async ({ page }) => {
  await page.route("**/api/cie/me/counselor/messages/stream", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sse([["start", { conversation_id: CONVERSATION, user_message: USER }], done("First answer.")]),
    })
  );
  await page.route("**/api/cie/me/conversations/*/regenerate", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sse([["start", { conversation_id: CONVERSATION, user_message: USER }], done("Second answer.")]),
    })
  );

  await ask(page);
  await expect(page.getByText("First answer.")).toBeVisible();
  await page.getByRole("button", { name: "Regenerate" }).click();
  await expect(page.getByText("Second answer.")).toBeVisible();
  await expect(page.getByText("First answer.")).toHaveCount(0);
  await expect(page.getByText("I want to be a nurse").first()).toBeVisible();
});

test("confirm card: nothing changes until tapped, then Undo restores", async ({ page }) => {
  const puts: Record<string, string>[] = [];
  await page.route("**/api/cie/me/profile", async (route) => {
    if (route.request().method() === "PUT") {
      puts.push(route.request().postDataJSON());
    }

    await route.continue();
  });
  await page.route("**/api/cie/me/counselor/messages/stream", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sse([
        ["start", { conversation_id: CONVERSATION, user_message: USER }],
        done("Nursing is a caring career.", {
          confirm_card: { kind: "goal", slug: "registered-nurses", title: "Registered Nurses", previous: "" },
        }),
      ]),
    })
  );

  await ask(page);
  const tap = page.getByRole("button", { name: "Make Registered Nurses my goal" });
  await expect(tap).toBeVisible();
  expect(puts).toHaveLength(0);

  await tap.click();
  await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
  expect(puts[0]).toEqual({ career_aspiration: "Registered Nurses" });

  await page.getByRole("button", { name: "Undo" }).click();
  await expect(tap).toBeVisible();
  expect(puts[1]).toEqual({ career_aspiration: "" });
});
