import { expect, test } from "./support";

const CARD = {
  id: "card-1",
  stage: "saved",
  posting: {
    id: 1,
    title: "Backend Developer",
    company_id: 10,
    company_name: "Acme",
    has_logo: false,
    url: "https://jobs.example/1",
  },
  contact: { role: "Engineering manager", name: "D••• T•••" },
  draft: "Hello",
  updated_at: "2026-12-12T08:00:00Z",
  note: null,
};

test("a saved card tells the viewer whom to reach out to", async ({ page, problems }) => {
  await page.route("**/api/v1/pipeline", (route) =>
    route.fulfill({ json: { cards: [CARD], quota: { used: 2, limit: 10 } } }),
  );
  await page.goto("/pipeline");
  const card = page.getByTestId("pipeline-card");
  await expect(card.getByText("Reach out to")).toBeVisible();
  await expect(card.getByText("Engineering manager")).toBeVisible();
  await expect(card.getByText("D••• T•••")).toBeVisible();
  expect(problems.console).toEqual([]);
});
