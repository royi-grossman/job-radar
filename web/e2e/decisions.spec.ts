import { expect, jobsTable, TITLES, test } from "./support";

test("a watchlist entry is saved in the database", async ({ page }) => {
  await page.goto("/jobs");
  await jobsTable(page).getByRole("row", { name: TITLES.fullStack }).click();
  const drawer = page.getByRole("dialog");
  await drawer.getByRole("button", { name: "Add to watchlist" }).click();
  await expect(drawer.getByRole("button", { name: "Remove" })).toBeVisible();
  await drawer.getByRole("button", { name: "Close" }).click();

  await page.goto("/jobs?tab=watchlist");
  const added = jobsTable(page).getByRole("row", { name: TITLES.fullStack });
  await expect(added).toContainText("Added by hand");

  await page.reload();
  await expect(added).toContainText("Added by hand");

  // Leave the data as it was.
  await added.click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Add to watchlist" }),
  ).toBeVisible();
});

test("a saved label is still counted after a reload", async ({ page }) => {
  await page.goto("/label");
  const progress = page.getByRole("progressbar", { name: "Labelled", exact: true });
  await expect(progress).toBeVisible();
  const before = Number(await progress.getAttribute("aria-valuenow"));
  const posting = page.getByTestId("label-title");
  await expect(posting).not.toBeEmpty();
  const title = await posting.innerText();

  await page.getByRole("radio", { name: "Fit", exact: true }).check({ force: true });
  await page.getByLabel("Role family").selectOption({ label: "Backend" });
  await page.getByLabel("Minimum years").fill("1");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(progress).toHaveAttribute("aria-valuenow", String(before + 1));

  await page.reload();
  await expect(page.getByRole("progressbar", { name: "Labelled", exact: true })).toHaveAttribute(
    "aria-valuenow",
    String(before + 1),
  );
  // The labelled posting is out of the queue.
  await expect(page.getByTestId("label-title")).not.toHaveText(title);
});

test("a rejected board stays out of the board check queue after a reload", async ({ page }) => {
  await page.goto("/review");
  const count = page.getByTestId("review-count");
  await expect(count).toHaveText(/\d+ waiting/);
  const waiting = Number((await count.innerText()).match(/\d+/)?.[0]);
  expect(waiting).toBeGreaterThan(0);
  const company = page.getByTestId("review-company");
  const name = await company.innerText();
  await expect(page.getByText(`Does this job board belong to ${name}?`)).toBeVisible();
  await expect(page.getByRole("img", { name: "Name match 93" })).toBeVisible();

  await page.getByRole("button", { name: "Reject" }).click();
  await expect(count).toHaveText(`${waiting - 1} waiting`);

  await page.reload();
  await expect(page.getByTestId("review-count")).toHaveText(`${waiting - 1} waiting`);
  await expect(page.getByTestId("review-company")).not.toHaveText(name);
});
