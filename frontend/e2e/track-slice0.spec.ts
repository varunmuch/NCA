import { expect, test, type Page } from "@playwright/test";

/**
 * NeoCity track (slice 0), mocked API. Phone (390 px) and desktop.
 * The Classes tab is reached through the Plan chat (/plan?start=1), which fetches its plan in the browser, so a fixture plan can be served with page.route. Nothing test-only ships to students.
 */

const CITATION = { source: "NeoCity Pathways four-year plan", url: "docs/sources/neocity-pathways.md", as_of: "2026-11-12" };
const CITATION_TEXT = "NeoCity Pathways four-year plan, as of 2026-11-12";
const OPTIONS = [
  { id: "computer-science-ai", name: "Computer Science / AI" },
  { id: "engineering", name: "Engineering" },
  { id: "biomedical", name: "Biomedical" },
];
const NOTES = [
  { id: "math-spanish", text: "Math and Spanish may vary for advanced students.", applies_to: "math_spanish", citation: CITATION },
  { id: "senior-science", text: "Counselors may place seniors in a different science.", applies_to: "year4_science", citation: CITATION },
];
const BANNED = /switch|wrong track|better for you|suit you better|leave your track|rank/i;

function trackInfo(track: string | null) {
  return {
    approved: true,
    track,
    name: OPTIONS.find((option) => option.id === track)?.name ?? "",
    needs_track: track === null,
    options: OPTIONS,
    track_year: track ? { n: 2, of: 4, pathway_course: "Human Body Systems" } : null,
    sheet_notes: track ? NOTES : [],
    citation: CITATION,
    classes: [],
    sheets: [],
  };
}

async function mockMe(page: Page, info: unknown, onboardingCompleted = true) {
  await page.route("**/api/cie/me", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: { ...body, profile: { ...body.profile, onboarding_completed: onboardingCompleted }, track_info: info } });
  });
}

async function mockTrackWrites(page: Page) {
  const calls: { put: unknown[]; undo: unknown[] } = { put: [], undo: [] };
  await page.route("**/api/cie/me/track", async (route) => {
    const body = route.request().postDataJSON();
    calls.put.push(body);
    const option = OPTIONS.find((item) => item.id === body.track);
    await route.fulfill({ json: { ok: true, summary: "Saved", data: { track: body.track, name: option?.name ?? "" }, undo_token: "tok-1" } });
  });
  await page.route("**/api/cie/me/track/undo", async (route) => {
    calls.undo.push(route.request().postDataJSON());
    await route.fulfill({ json: { ok: true, summary: "Undone", data: { track: null, name: "" } } });
  });
  return calls;
}

async function noSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

test.beforeEach(async ({ page }, info) => {
  if (info.project.name === "phone") await page.setViewportSize({ width: 390, height: 844 });
});

test("tracks not approved: no track question on /welcome, Home or Profile", async ({ page }) => {
  await mockMe(page, { approved: false });
  await page.goto("/welcome");
  await expect(page.getByRole("heading", { name: /let's get you started/i })).toBeVisible();
  await expect(page.getByText("Which NeoCity track are you in?")).toHaveCount(0);
  await expect(page.getByText(/Two quick questions/)).toBeVisible();

  await page.goto("/profile");
  await expect(page.getByRole("heading", { level: 1, name: "Your grades, resume and interests" })).toBeVisible();
  await expect(page.getByTestId("track-correction")).toHaveCount(0);

  await page.goto("/");
  await expect(page.getByTestId("track-prompt")).toHaveCount(0);
  await expect(page.getByTestId("track-year")).toHaveCount(0);
});

test("onboarding: a radio group with three tracks and Not chosen yet; a tap saves and Undo restores", async ({ page }) => {
  await mockMe(page, trackInfo(null), false);
  const calls = await mockTrackWrites(page);
  await page.goto("/welcome");

  const group = page.getByRole("radiogroup", { name: "Which NeoCity track are you in?" });
  await expect(group).toBeVisible();
  await expect(group.getByRole("radio")).toHaveCount(4);
  await expect(group.getByRole("radio", { name: "Not chosen yet" })).toHaveAttribute("aria-checked", "true");
  for (const radio of await group.getByRole("radio").all()) {
    expect((await radio.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
  await noSidewaysScroll(page);

  await group.getByRole("radio", { name: "Engineering" }).click();
  await expect(group.getByRole("radio", { name: "Engineering" })).toHaveAttribute("aria-checked", "true");
  expect(calls.put).toEqual([{ track: "engineering" }]);
  await expect(page.getByRole("status").filter({ hasText: "You're in Engineering." }).first()).toBeVisible();

  const undo = page.getByRole("button", { name: "Undo" });
  expect((await undo.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await undo.click();
  expect(calls.undo).toEqual([{ undo_token: "tok-1" }]);
  await expect(group.getByRole("radio", { name: "Not chosen yet" })).toHaveAttribute("aria-checked", "true");
});

test("Home: a student with no track gets the one-time card above Next Step", async ({ page }) => {
  await mockMe(page, trackInfo(null));
  await mockTrackWrites(page);
  await page.goto("/");
  test.skip(/welcome/.test(page.url()), "The test student has not finished onboarding, so Home redirects.");

  const card = page.getByTestId("track-prompt");
  await expect(card.getByRole("heading", { name: "Which NeoCity track are you in?" })).toBeVisible();
  const cardBox = (await card.boundingBox())!;
  const nextBox = (await page.locator("#next-step-title").boundingBox())!;
  expect(cardBox.y).toBeLessThan(nextBox.y);
  await noSidewaysScroll(page);
  await expect(card).not.toContainText(BANNED);
});

test("Home and My Path: Year 2 of 4, the sheet notes and the citation", async ({ page }) => {
  await mockMe(page, trackInfo("biomedical"));
  await page.goto("/");
  test.skip(/welcome/.test(page.url()), "The test student has not finished onboarding, so Home redirects.");

  const year = page.getByTestId("track-year");
  await expect(year).toContainText("Year 2 of 4: Human Body Systems");
  await expect(year).toContainText("Math and Spanish may vary");
  await expect(year).toContainText("Counselors may place seniors");
  await expect(year).toContainText(CITATION_TEXT);
  await expect(page.getByTestId("track-prompt")).toHaveCount(0);
  await noSidewaysScroll(page);

  await page.goto("/plan");
  await expect(page.getByTestId("track-year")).toContainText("Year 2 of 4: Human Body Systems");
});

test("Profile: a plain correction that changes the track and offers Undo, with no switch advice", async ({ page }) => {
  await mockMe(page, trackInfo("biomedical"));
  const calls = await mockTrackWrites(page);
  await page.goto("/profile");

  const card = page.getByTestId("track-correction");
  await expect(card.getByRole("heading", { name: "Picked the wrong one? Change it here" })).toBeVisible();
  await expect(card).not.toContainText(BANNED);
  await expect(card.getByRole("radio", { name: "Biomedical" })).toHaveAttribute("aria-checked", "true");
  await noSidewaysScroll(page);

  await card.getByRole("radio", { name: "Computer Science / AI" }).click();
  expect(calls.put).toEqual([{ track: "computer-science-ai" }]);
  await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
});

test("Quick quiz: 1-3 matches, an honest line when fewer, a bridge note only with its source", async ({ page }) => {
  const questions = Array.from({ length: 8 }, (_, i) => ({
    id: `q${i + 1}`,
    prompt: `Question ${i + 1}?`,
    options: [{ id: "a", label: `Option A${i + 1}` }, { id: "b", label: `Option B${i + 1}` }],
  }));
  const reasons = [{ text: "You like helping.", signals: [{ kind: "quick_quiz", label: "Option A1" }] }];
  const result = {
    matches: [
      { slug: "nurses", title: "Registered Nurses", reasons },
      { slug: "teachers", title: "Teachers", reasons, bridge: { note: "Some teachers start in science.", source: "Sheet bridge", url: "https://example.org/bridge", as_of: "2026-11-12" } },
    ],
    fewer_matches: true,
    note: "These are ideas to check, not a test result.",
    links: [],
    taken_at: "2026-11-12T00:00:00Z",
  };
  await page.route("**/api/cie/me/quick-quiz", async (route) => {
    await route.fulfill({ json: route.request().method() === "POST" ? result : { questions, result } });
  });
  await page.goto("/quick-quiz");

  await expect(page.getByRole("heading", { name: "2 careers to check out" })).toBeVisible();
  await expect(page.getByTestId("fewer-matches")).toContainText("Only 2 careers fit");
  await expect(page.getByText("Some teachers start in science.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Sheet bridge" })).toHaveAttribute("href", "https://example.org/bridge");
  await expect(page.getByText("Sheet bridge")).toHaveCount(1);
  await noSidewaysScroll(page);
});

/** A plan as the Plan chat shows it. The chat fetches it in the browser, so page.route can serve this fixture. */
function planFixture(tracked: boolean) {
  const info = trackInfo(tracked ? "biomedical" : null);
  const sheets = OPTIONS.map((option) => ({
    track: option.id,
    name: option.name,
    years: [1, 2, 3, 4].map((year) => ({
      year,
      grade: `${8 + year}th grade`,
      classes: [{ row: "pathway", course: `${option.name} course ${year}`, citation: CITATION }],
    })),
  }));
  const track = { ...info, sheets: tracked ? [] : sheets };

  return {
    id: "fixture-plan",
    lineage_id: "fixture-lineage",
    version: 1,
    status: "draft",
    title: "Fixture plan",
    career_goal: "Registered Nurses",
    cta: "",
    due_date: null,
    source: null,
    description: "",
    updated_at: "2026-11-12T00:00:00Z",
    versions: [],
    task_status: {},
    timeline_id: null,
    track,
    content: {
      schema: 2,
      title: "Fixture plan",
      career_goal: "Registered Nurses",
      career_direction: "Fixture.",
      pathway: {
        career_slug: "registered-nurses",
        career_title: "Registered Nurses",
        summary: "",
        courses: tracked ? [{ course: "Human Body Systems", grade: "10th grade", kind: "Honors", why: "", citation: CITATION }] : [],
        majors: [],
        colleges: [],
        certifications: [],
        education_survey: null,
        sources: {},
        track: track.track,
        track_year: track.track_year,
        sheet_notes: track.sheet_notes,
        citation: CITATION,
        sheets: track.sheets,
      },
    },
  };
}

async function openClassesTab(page: Page, tracked: boolean) {
  const plan = planFixture(tracked);
  await mockMe(page, trackInfo(tracked ? "biomedical" : null));
  await page.route("**/api/cie/me/plans/**", async (route) => {
    if (route.request().method() === "POST" && route.request().url().endsWith("/stream")) {
      await route.fulfill({ contentType: "text/event-stream", body: `event: done\ndata: ${JSON.stringify({ plan })}\n\n` });
    } else if (route.request().method() === "GET") {
      await route.fulfill({ json: plan });
    } else {
      await route.fallback();
    }
  });
  await page.goto("/plan?start=1");
  test.skip(/welcome|login/.test(page.url()), "The test student can't open My Path.");
  const tab = page.getByRole("tab", { name: "Classes" });
  await expect(tab).toBeVisible();
  await tab.click();
  return page.getByRole("tabpanel", { name: "Classes" });
}

test("Classes tab: Year 2 of 4, both sheet notes and the citation on each class", async ({ page }) => {
  const panel = await openClassesTab(page, true);
  await expect(panel.getByTestId("track-year")).toContainText("Year 2 of 4: Human Body Systems");
  await expect(panel.getByTestId("track-year")).toContainText("Math and Spanish may vary");
  await expect(panel.getByTestId("track-year")).toContainText("Counselors may place seniors");
  await expect(panel.getByText("Human Body Systems", { exact: true })).toBeVisible();
  await expect(panel.getByText(CITATION_TEXT)).toHaveCount(2);
  await expect(panel.getByTestId("track-sheets")).toHaveCount(0);
  await noSidewaysScroll(page);
});

test("Classes tab: a student with no track sees three labeled sheets, side by side on desktop and stacked on a phone", async ({ page }, info) => {
  const panel = await openClassesTab(page, false);
  const sheets = panel.getByTestId("track-sheets").getByRole("article");
  await expect(sheets).toHaveCount(3);
  for (const option of OPTIONS) {
    await expect(panel.getByRole("article", { name: `${option.name} classes` })).toBeVisible();
    await expect(panel.getByRole("article", { name: `${option.name} classes` })).toContainText(CITATION_TEXT);
  }
  // Never mixed: a sheet holds only its own track's classes.
  await expect(panel.getByRole("article", { name: "Engineering classes" })).not.toContainText("Biomedical course");
  const boxes = await Promise.all([0, 1, 2].map((n) => sheets.nth(n).boundingBox()));
  if (info.project.name === "phone") {
    expect(boxes[1]!.y).toBeGreaterThan(boxes[0]!.y + boxes[0]!.height - 1);
  } else {
    expect(Math.abs(boxes[0]!.y - boxes[1]!.y)).toBeLessThan(2);
    expect(boxes[1]!.x).toBeGreaterThan(boxes[0]!.x);
    expect(Math.abs(boxes[1]!.y - boxes[2]!.y)).toBeLessThan(2);
  }
  await expect(panel).not.toContainText(BANNED);
  await noSidewaysScroll(page);
});
