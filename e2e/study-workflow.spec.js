import { test, expect } from "@playwright/test";
import fs from "fs";
import path from "path";
test.use({ screenshot: "only-on-failure", trace: "retain-on-failure" });
const base = process.env.STUDY_DEMO_URL || "http://127.0.0.1:4176";
const out = path.resolve("artifacts/study-workflow");
const sample = path.resolve("backend/data/study/sample-paper.json");
async function shot(page, name) {
  await page.screenshot({ path: `${out}/${name}.png`, fullPage: true });
}
test("syllabus → upload → review → practice → flashcards, tutor and path", async ({
  page,
}) => {
  test.setTimeout(180000);
  page.setDefaultTimeout(15000);
  fs.mkdirSync(out, { recursive: true });
  const errors = [];
  page.on("pageerror", (e) => {
    errors.push(e.message);
    fs.appendFileSync(`${out}/runtime-errors.log`, e.message + "\n");
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base + "/workflow");
  await page.getByRole("button", { name: "Open the study workspace" }).click();
  await expect(page).toHaveURL(/\/study$/);
  const syllabus = page.getByLabel("Study syllabus");
  await syllabus.selectOption({ label: "CBSE Class 10 · 2026–27" });
  await expect(syllabus.locator("option:checked")).toHaveText(
    "CBSE Class 10 · 2026–27",
  );
  await expect(
    page.getByRole("heading", { name: "Study workspace", exact: true }),
  ).toBeVisible();
  await shot(page, "01-study-home");
  await page
    .locator(".study-subject-tile")
    .filter({ hasText: "Mathematics" })
    .click();
  await page
    .getByRole("link")
    .filter({ hasText: /14Probability/ })
    .count();
  await page
    .locator(".study-chapter-row")
    .filter({ hasText: "Probability" })
    .last()
    .click();
  await expect(
    page.getByRole("heading", { name: "Probability", exact: true }),
  ).toBeVisible();
  await shot(page, "02-probability-chapter");
  await page.goto(
    base + "/study/upload?subject=mathematics&chapter=probability",
  );
  const name = `Original probability practice ${Date.now()}`;
  await page.getByLabel("Title", { exact: true }).fill(name);
  await page.locator("input[type=file]").setInputFiles(sample);
  await page.getByRole("button", { name: "Upload for review" }).click();
  await expect(
    page.getByRole("heading", { name: "Paper library" }),
  ).toBeVisible();
  const row = page.locator(".study-paper-row").filter({ hasText: name }).last();
  await row.getByRole("button", { name: "Review tags" }).click();
  await expect(
    page.getByRole("heading", { name: "Question 10", exact: true }),
  ).toBeVisible();
  await shot(page, "03-review-tags");
  const save = page.waitForResponse(
    (r) => r.url().includes("/confirm") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Confirm & save paper" }).click();
  const pid = (await (await save).json()).paper_id;
  await expect(page).toHaveURL(/\/study\/paper\//);
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await shot(page, "03b-paper-preview");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download PDF" }).click();
  await (await download).saveAs(`${out}/sample-practice-paper.pdf`);
  await page.getByRole("button", { name: "Start timed attempt" }).click();
  await expect(page.getByRole("timer")).toBeVisible();
  const qs = JSON.parse(fs.readFileSync(sample, "utf8")).questions;
  for (let i = 0; i < qs.length; i++)
    await page
      .locator(`input[name="q${i}"]`)
      .nth(i < 4 ? 1 : 0)
      .check();
  // A failed save preserves the form, then a successful save survives reload.
  await page.route("**/study/attempts/*/answers", (r) =>
    r.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Could not save. Please retry." }),
    }),
  );
  await page.getByRole("button", { name: "Save answers" }).click();
  await expect(page.getByRole("alert")).toContainText("Could not save");
  await expect(page.locator("input[name=q0]").nth(1)).toBeChecked();
  await page.unroute("**/study/attempts/*/answers");
  await page.getByRole("button", { name: "Save answers" }).click();
  await expect(page.locator(".study-root").getByRole("status")).toContainText(
    "Answers saved",
  );
  const attemptUrl = page.url();
  await page.reload();
  await expect(page.locator("input[name=q0]").nth(1)).toBeChecked();
  await shot(page, "04-attempt-saved");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot(page, "05-attempt-mobile");
  await page.getByRole("button", { name: "Submit attempt" }).click();
  await expect(
    page.getByRole("heading", { name: "Know what to do next." }),
  ).toBeVisible();
  await expect(page.locator(".study-result-score")).toContainText("12");
  await shot(page, "06-results-mobile");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await shot(page, "07-results-desktop");
  await page.getByRole("button", { name: "Mistakes to flashcards" }).click();
  await expect(page).toHaveURL(/\/flashcards\/set\//);
  await expect(page.locator("body")).toContainText("Revisit");
  await shot(page, "08-native-flashcards");
  await page.goto(attemptUrl);
  await page.getByRole("button", { name: "Create learning path" }).click();
  await expect(page).toHaveURL(/\/learning-paths\//);
  await expect(page.locator(".study-context-banner")).toContainText(
    "Probability",
  );
  await shot(page, "09-native-learning-path");
  await page.goto(attemptUrl);
  await page.getByRole("button", { name: "Ask AI tutor" }).click();
  await expect(page).toHaveURL(/\/ai-chat\//);
  await expect(page.locator(".study-context-banner")).toContainText(
    "Probability",
  );
  await shot(page, "10-native-ai-chat");
  const chatUrl = page.url();
  await page.goto(base + "/study/practice");
  await page.getByRole("button", { name: "Build paper", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: /20-mark practice/ }),
  ).toBeVisible();
  await expect(page.locator(".study-intro")).toContainText("20 marks");
  await shot(page, "11-built-paper");
  await page.goto(base + "/study/me");
  await page.getByLabel("Syllabus name").fill("Demo · Foundation course");
  await page.getByLabel("Subject name", { exact: true }).fill("Mechanics");
  await page
    .getByLabel("Chapters (one per line)")
    .fill("Motion\nForces\nEnergy");
  await page.getByRole("button", { name: "Create custom syllabus" }).click();
  await expect(
    page.getByRole("heading", { name: "Mechanics", exact: true }),
  ).toBeVisible();
  await shot(page, "12-custom-syllabus");
  await page.goto(chatUrl);
  await page.locator(".study-context-banner a").click();
  await expect(
    page.getByRole("heading", { name: "Probability", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".study-breadcrumb")).toContainText(
    "CBSE Class 10",
  );
  await page.goto(base + "/study/me");
  await page
    .getByLabel("Active syllabus")
    .selectOption({ label: "CBSE Class 10 · 2026–27" });
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.locator(".study-root").getByRole("status")).toContainText(
    "saved",
  );
  await page.goto(base + "/study");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot(page, "13-home-mobile");
  await expect(page.locator(".shc-sidebar")).toHaveCount(0);
  await expect(
    page.getByRole("navigation", { name: "Study navigation" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  fs.writeFileSync(
    `${out}/results.json`,
    JSON.stringify(
      {
        status: "passed",
        paper_id: pid,
        attempt_url: attemptUrl,
        checks: [
          "private upload extraction and review",
          "PDF export",
          "failed save preserves answers",
          "saved answers survive reload",
          "server scoring 12/20",
          "mobile and desktop results",
          "native mistake flashcards",
          "native chapter learning path",
          "native chapter-bound chat",
          "exact 20-mark bank build",
          "custom syllabus",
          "mobile overflow",
        ],
        runtime_errors: errors,
      },
      null,
      2,
    ),
  );
  expect(errors).toEqual([]);
});

test("pasted chapter notes remain visible and a fast device clock does not end an attempt", async ({
  page,
}) => {
  test.setTimeout(90000);
  page.setDefaultTimeout(15000);
  await page.goto(base + "/workflow");
  await page.getByRole("button", { name: "Open the study workspace" }).click();
  await expect(page).toHaveURL(/\/study$/);
  const syllabus = page.getByLabel("Study syllabus");
  await syllabus.selectOption({ label: "CBSE Class 10 · 2026–27" });
  await expect(syllabus.locator("option:checked")).toHaveText(
    "CBSE Class 10 · 2026–27",
  );
  await page.goto(
    base + "/study/upload?subject=mathematics&chapter=probability",
  );
  const title = "My probability reference " + Date.now();
  await page.getByLabel("Title", { exact: true }).fill(title);
  await page.getByLabel("Material type").selectOption("notes");
  await page
    .getByLabel("Or paste the paper / notes")
    .fill(
      "For equally likely outcomes, divide favourable outcomes by all possible outcomes. The gold counter belongs in the denominator too.",
    );
  await page.getByRole("button", { name: "Upload for review" }).click();
  await expect(page).toHaveURL(/\/study\/subjects\/mathematics\/probability/);
  const row = page.locator(".study-paper-row").filter({ hasText: title });
  await row.getByRole("button", { name: "Read notes" }).click();
  await expect(page.locator(".study-notes")).toContainText("gold counter");
  await shot(page, "14-private-notes");
  await page.goto(base + "/study/papers");
  await page
    .locator(".study-paper-row")
    .getByRole("button", { name: "Attempt", exact: true })
    .first()
    .click();
  await expect(page.getByRole("timer")).toBeVisible();
  await page.addInitScript(() => {
    const original = Date.now;
    Date.now = () => original() + 2 * 60 * 60 * 1000;
  });
  await page.reload();
  await expect(page.getByRole("timer")).toBeVisible();
  await expect(page.getByRole("timer")).not.toContainText("0:00");
  const firstOption = page.locator("input[name=q0]").first();
  if (await firstOption.count()) {
    await firstOption.check();
    await expect(
      page.locator(".study-sticky-actions [role=status]"),
    ).toContainText("Answers saved");
    await page.reload();
    await expect(firstOption).toBeChecked();
  }
  await shot(page, "15-server-clock-attempt");
});

test("study syllabus switches classes and exams and persists on reload", async ({
  page,
}) => {
  await page.goto(base + "/workflow");
  await page.getByRole("button", { name: "Open the study workspace" }).click();
  const syllabus = page.getByLabel("Study syllabus");
  for (const [label, chapter] of [
    ["CBSE Class 11 · 2026–27", "Laws of Motion"],
    ["CBSE Class 12 · 2026–27", "Current Electricity"],
    ["NEET (UG) · 2026", "Experimental Skills"],
  ]) {
    await syllabus.selectOption({ label });
    await expect(syllabus.locator("option:checked")).toHaveText(label);
    await page
      .locator(".study-subject-tile")
      .filter({ hasText: "Physics" })
      .click();
    await expect(
      page.getByRole("link", { name: new RegExp(chapter) }).first(),
    ).toBeVisible();
  }
  await page.reload();
  await expect(syllabus.locator("option:checked")).toHaveText(
    "NEET (UG) · 2026",
  );
  await syllabus.selectOption({ label: "CBSE Class 10 · 2026–27" });
  await expect(
    page.locator(".study-subject-tile").filter({ hasText: "Social Science" }),
  ).toBeVisible();
});

test("subject sources round-trip through ContextHub and the tutor", async ({
  page,
}) => {
  await page.goto(base + "/workflow");
  await page.getByRole("button", { name: "Open the study workspace" }).click();
  await page
    .getByLabel("Study syllabus")
    .selectOption({ label: "CBSE Class 10 · 2026–27" });
  await page
    .locator(".study-subject-tile")
    .filter({ hasText: "Mathematics" })
    .click();
  await page.getByRole("link", { name: "Manage in ContextHub" }).click();
  await expect(
    page.getByRole("heading", { name: "Document Library" }),
  ).toBeVisible();
  const fixtureName = process.env.STUDY_CONTEXT_FIXTURE;
  if (fixtureName) {
    const source = page
      .locator(".cxh-lib-row")
      .filter({ hasText: fixtureName });
    await expect(source).toBeVisible();
    const unlink = source.getByRole("button", { name: "Unlink source" });
    if (await unlink.isVisible()) {
      await unlink.click();
    }
    await source.getByRole("button", { name: "Link to study" }).click();
    await expect(unlink).toBeVisible();
    await page.getByRole("link", { name: "Return to study" }).click();
    await expect(
      page.getByRole("region", { name: "ContextHub sources" }),
    ).toContainText(fixtureName);
  } else {
    await page.getByRole("link", { name: "Return to study" }).click();
  }
  await page.getByRole("button", { name: "Ask AI tutor" }).click();
  await expect(page).toHaveURL(/\/ai-chat\//);
  await expect(page.locator(".study-context-banner")).toContainText(
    "Mathematics",
  );
  await page.locator(".study-context-banner a").click();
  await expect(
    page.getByRole("heading", { name: "Mathematics", exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: test.info().outputPath("study-subject-mobile.png"),
    fullPage: true,
  });
  await page.getByText("More subject tools", { exact: true }).click();
  await page.getByRole("button", { name: "Create knowledge map" }).click();
  await expect(page).toHaveURL(/\/knowledge-map\/\d+$/);
  await expect(page.locator(".study-context-banner")).toContainText("Mathematics");

});

test("long study pages keep their surface and narrow workspace controls stay in bounds", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto(base + "/workflow");
  await page.getByRole("button", { name: "Open the study workspace" }).click();
  await expect(page).toHaveURL(/\/study$/);
  await page.getByLabel("Study syllabus").selectOption({ label: "CBSE Class 10 · 2026–27" });

  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 820, height: 720 },
    { width: 390, height: 844 },
    { width: 320, height: 640 },
  ]) {
    await page.setViewportSize(viewport);
    for (const [route, heading] of [
      ["/study/home", "Study workspace"],
      ["/study/subjects", "Your subjects"],
      ["/study/chapter/mathematics/probability", "Probability"],
      ["/study/papers", "Paper library"],
      ["/study/upload", "Bring your material in."],
      ["/study/practice", "Build your next paper."],
      ["/study/me", "My syllabus"],
    ]) {
      await page.goto(base + route);
      await expect(page.getByRole("heading", { name: heading, exact: true, level: 1 })).toBeVisible();
      const layout = await page.locator(".shc-main").evaluate(main => {
        const texture = main.querySelector(".shc-main-texture > .cb-tile-texture");
        const sidebarTexture = document.querySelector(".shc-sidebar > .cb-tile-texture");
        const originalTexture = ["::before", "::after"].every(pseudo => {
          const style = getComputedStyle(texture, pseudo);
          return sidebarTexture
            ? style.backgroundImage === getComputedStyle(sidebarTexture, pseudo).backgroundImage
                && style.mixBlendMode === getComputedStyle(sidebarTexture, pseudo).mixBlendMode
                && style.opacity === getComputedStyle(sidebarTexture, pseudo).opacity
            : style.backgroundImage !== "none";
        });
        const initialTop = texture.getBoundingClientRect().top;
        const initialScroll = main.scrollTop;
        main.scrollTop = main.scrollHeight;
        const anchored = Math.abs(texture.getBoundingClientRect().top - initialTop) <= 1
          && Math.abs(texture.getBoundingClientRect().height - main.clientHeight) <= 1;
        main.scrollTop = initialScroll;
        const sections = [...main.querySelectorAll(".study-subject-grid, .study-columns, .study-tabs, form, fieldset")];
        const bounds = main.getBoundingClientRect();
        const nav = document.querySelector(".study-mobile-nav");
        return {
          originalTexture, anchored,
          fits: [main, ...sections].every(element => element.scrollWidth <= element.clientWidth + 1),
          navClearsContent: !nav || nav.getBoundingClientRect().top >= bounds.bottom - 1,
        };
      });
      expect(layout, `${route} at ${viewport.width}px`).toEqual({
        originalTexture: true, anchored: true, fits: true, navClearsContent: true,
      });
    }
  }

  for (const [route, selector] of [
    ["/learning-paths", ".lp-library-tools, .lp-filter-row, .lp-route-title"],
    ["/notes/my-notes", ".nt-library-title"],
    ["/contexthub", ".cxh-ledger-tools"],
  ]) {
    await page.goto(base + route);
    const elements = page.locator(selector);
    await expect(elements.first()).toBeVisible();
    expect(await elements.evaluateAll(items => items.every(
      item => item.scrollWidth <= item.clientWidth + 1,
    )), route).toBe(true);
  }
});
