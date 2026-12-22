import { bodyRows, expect, test } from "./support";

test("the companies hiring most come first, and one without open roles shows a dash", async ({
  page,
}) => {
  await page.goto("/companies");
  const rows = bodyRows(page.getByRole("table", { name: "Companies" }));
  await expect(rows).toHaveCount(6);
  const names = rows.getByTestId("company-name");
  // Three roles each for the first two, then two, one and none.
  await expect(names).toHaveText([
    "Lumen Robotics",
    "Northwind Labs",
    "Quartz Analytics",
    "Harbor Systems",
    "Pine Logistics",
    "Willow Health",
  ]);
  const roles = rows.locator("td:last-child");
  await expect(roles).toHaveText(["3", "3", "2", "1", "—", "—"]);
});
