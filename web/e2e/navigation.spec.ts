import { expect, test } from "./support";

const SCREENS = [
  { link: "Dashboard", heading: "Dashboard", ready: "Live feed" },
  { link: "Jobs", heading: "Jobs", ready: "Junior Backend Engineer" },
  { link: "Companies", heading: "Companies", ready: "Northwind Labs" },
  { link: "Applications", heading: "Applications", ready: "Messages today" },
  { link: "Board check", heading: "Board check", ready: /\d+ waiting/ },
  { link: "Sources", heading: "Sources", ready: "Company dataset" },
  { link: "Label", heading: "Label", ready: "Labelled" },
  { link: "Settings", heading: "Settings", ready: "Appearance" },
] as const;

test("every main navigation link opens its screen without errors", async ({ page, problems }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const screen of SCREENS) {
    await test.step(screen.link, async () => {
      await nav.getByRole("link", { name: screen.link }).click();
      await expect(page.getByRole("heading", { level: 1, name: screen.heading })).toBeVisible();
      await expect(page.getByText(screen.ready).first()).toBeVisible();
    });
  }
  expect(problems.console).toEqual([]);
  expect(problems.responses).toEqual([]);
});
