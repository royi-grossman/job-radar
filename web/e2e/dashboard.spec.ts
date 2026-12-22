import { expect, TITLES, test } from "./support";

test("the dashboard shows the seeded numbers, feed and top companies", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();

  const counts = {
    "New this week": "8",
    "Fit for you": "5",
    "Open postings in Israel": "9",
    "Approved boards": "4",
    "Companies tracked": "6",
  };
  for (const [label, value] of Object.entries(counts)) {
    const card = page.getByText(label, { exact: true }).locator("xpath=../..");
    await expect(card.getByTestId("count-value")).toHaveText(value);
  }

  const feed = page.getByRole("list", { name: "Live feed" });
  await expect(feed.getByRole("button", { name: TITLES.junior })).toBeVisible();
  await expect(
    page
      .getByRole("list", { name: "Companies with the most open roles" })
      .getByText("Northwind Labs"),
  ).toBeVisible();
});
