import { bodyRows, expect, jobsTable, TITLES, test } from "./support";

function row(page: Parameters<typeof jobsTable>[0], title: string) {
  return jobsTable(page).getByRole("row", { name: title });
}

test("the tabs change the list", async ({ page }) => {
  await page.goto("/jobs");
  const rows = bodyRows(jobsTable(page));

  // For me: open postings in Israel that fit or may fit.
  await expect(rows).toHaveCount(6);
  await expect(row(page, TITLES.junior)).toBeVisible();
  await expect(row(page, TITLES.senior)).toHaveCount(0);

  await page.getByRole("tab", { name: "All" }).click();
  await expect(rows).toHaveCount(9);
  await expect(row(page, TITLES.senior)).toBeVisible();
  await expect(row(page, TITLES.abroad)).toHaveCount(0);

  await page.getByRole("tab", { name: "Watchlist" }).click();
  await expect(rows).toHaveCount(1);
  await expect(row(page, TITLES.watchedCompany)).toContainText("Watched company");
});

test("a filter narrows the list and survives a reload", async ({ page }) => {
  await page.goto("/jobs?tab=all");
  const rows = bodyRows(jobsTable(page));
  await expect(rows).toHaveCount(9);

  await page.getByRole("checkbox", { name: "Not a fit" }).check();
  await expect(rows).toHaveCount(3);
  await expect(page).toHaveURL(/verdict=.*unfit/);

  await page.reload();
  await expect(page.getByRole("checkbox", { name: "Not a fit" })).toBeChecked();
  await expect(rows).toHaveCount(3);
  for (const title of [TITLES.senior, TITLES.devops, TITLES.qa]) {
    await expect(row(page, title)).toBeVisible();
  }

  await page.getByRole("checkbox", { name: "Include closed" }).check();
  await expect(page).toHaveURL(/include_closed=true/);
  await page.getByRole("checkbox", { name: "Not a fit" }).uncheck();
  await expect(rows).toHaveCount(10);
  await expect(row(page, TITLES.closed)).toBeVisible();
});

test("a posting abroad is tagged in the list and in its drawer", async ({ page }) => {
  await page.goto("/jobs?tab=all&include_abroad=true");
  await expect(bodyRows(jobsTable(page))).toHaveCount(10);
  await expect(jobsTable(page).getByText("Abroad", { exact: true })).toHaveCount(1);
  await expect(row(page, TITLES.abroad).getByText("Abroad", { exact: true })).toBeVisible();

  await row(page, TITLES.abroad).click();
  await expect(page.getByRole("dialog").getByText("Abroad", { exact: true })).toBeVisible();
});

test("a posting opens with its score breakdown and evidence, and closes again", async ({
  page,
}) => {
  await page.goto("/jobs");
  await row(page, TITLES.cvMatch).click();

  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: TITLES.cvMatch })).toBeVisible();
  await expect(page).toHaveURL(/posting=\d+/);

  const score = drawer
    .locator("section")
    .filter({ has: page.getByRole("heading", { name: "Score" }) });
  await expect(score.getByText("CV match", { exact: true })).toBeVisible();
  await expect(score.getByText("CV similarity 0.90")).toBeVisible();
  await expect(score.getByText("Verdict", { exact: true })).toBeVisible();

  const evidence = drawer
    .locator("section")
    .filter({ has: page.getByRole("heading", { name: "Evidence" }) });
  await expect(evidence.getByText("Minimum years")).toBeVisible();
  await expect(evidence.getByText("1 year of experience")).toBeVisible();

  await drawer.getByRole("button", { name: "Close" }).click();
  await expect(drawer).toBeHidden();
  await expect(page).not.toHaveURL(/posting=/);
  await expect(row(page, TITLES.cvMatch)).toBeVisible();
});

test("a posting without a CV match lists no line for it", async ({ page }) => {
  await page.goto("/jobs");
  await row(page, TITLES.junior).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: TITLES.junior })).toBeVisible();
  await expect(drawer.getByTestId("score-factor").filter({ hasText: "Verdict" })).toBeVisible();
  await expect(drawer.getByText("CV match", { exact: true })).toHaveCount(0);
});

test("a Hebrew title is displayed right to left", async ({ page }) => {
  await page.goto("/jobs?tab=all");
  const title = jobsTable(page).getByText(TITLES.hebrew);
  await expect(title).toBeVisible();
  await expect(title).toHaveCSS("direction", "rtl");
  await expect(jobsTable(page).getByText(TITLES.junior)).toHaveCSS("direction", "ltr");

  await row(page, TITLES.hebrew).click();
  await expect(page.getByRole("dialog").getByRole("heading", { name: TITLES.hebrew })).toHaveCSS(
    "direction",
    "rtl",
  );
});
