import { expect, jobsTable, TITLES, test } from "./support";

test("a senior-only profile turns a senior posting into a fit, and Reset undoes it", async ({
  page,
}) => {
  const senior = () => jobsTable(page).getByRole("row", { name: TITLES.senior });

  await page.goto("/jobs?tab=all");
  await expect(senior()).toContainText("Not a fit");

  await page.goto("/settings");
  await page.getByRole("checkbox", { name: "Entry" }).uncheck();
  await page.getByRole("checkbox", { name: "Senior" }).check();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();

  try {
    await page.goto("/jobs?tab=all");
    await expect(senior()).toContainText("Fit");
    await expect(senior()).not.toContainText("Not a fit");
  } finally {
    await page.goto("/settings");
    await page.getByRole("button", { name: "Reset to default" }).click();
    await expect(page.getByText("Using the default profile.")).toBeVisible();
  }

  await page.goto("/jobs?tab=all");
  await expect(senior()).toContainText("Not a fit");
});
