import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "./support/fake-api";
import { dashboard, jobDrawer, jobRow, jobsPage } from "./support/fixtures";
import { renderApp } from "./support/render";

test("the five counts come from the dashboard endpoint", async () => {
  const api = createFakeApi({
    "GET /api/v1/dashboard": () =>
      dashboard({
        new_this_week: 3,
        fit_open: 1,
        open_israel_postings: 1234,
        approved_boards: 56,
        companies: 789,
      }),
  });
  renderApp({ path: "/", api });
  const cards = [
    ["new_this_week", "New this week", "3"],
    ["fit_open", "Fit for you", "1"],
    ["open_israel_postings", "Open postings in Israel", "1,234"],
    ["approved_boards", "Approved boards", "56"],
    ["companies", "Companies tracked", "789"],
  ] as const;
  for (const [field, label, value] of cards) {
    const card = await screen.findByTestId(`count-card-${field}`);
    expect(card).toHaveTextContent(label);
    await waitFor(() => expect(within(card).getByTestId("count-value")).toHaveTextContent(value));
  }
});

test("the feed starts with the most recently seen postings, without animation", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs": () =>
      jobsPage([jobRow({ id: 2, title: "Newer" }), jobRow({ id: 1, title: "Older" })]),
  });
  renderApp({ path: "/", api });
  const items = await screen.findAllByTestId("feed-item");
  expect(items.map((item) => item.getAttribute("data-posting-id"))).toEqual(["2", "1"]);
  for (const item of items) {
    expect(item).toHaveAttribute("data-enter", "none");
  }
  expect(screen.getByRole("list", { name: "Live feed" })).toContainElement(items[0] as HTMLElement);
  const query = api.callsTo("GET /api/v1/jobs")[0]?.query;
  expect(query?.get("tab")).toBe("all");
  expect(query?.get("sort")).toBe("date");
  expect(query?.get("limit")).toBe("20");
});

test("only a posting abroad is tagged in the feed", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs": () => jobsPage([jobRow({ id: 2, abroad: true }), jobRow({ id: 1 })]),
  });
  renderApp({ path: "/", api });
  const [abroad, local] = await screen.findAllByTestId("feed-item");
  expect(within(abroad as HTMLElement).getByTestId("abroad-chip")).toHaveTextContent("Abroad");
  expect(within(local as HTMLElement).queryByTestId("abroad-chip")).not.toBeInTheDocument();
});

test("clicking a feed item opens its drawer", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs": () => jobsPage([jobRow({ id: 4, title: "Data engineer" })]),
    "GET /api/v1/jobs/:id": () => jobDrawer({ id: 4, title: "Data engineer" }),
  });
  const { router, user } = renderApp({ path: "/", api });
  const item = await screen.findByTestId("feed-item");
  await user.click(within(item).getByRole("button", { name: /Data engineer/ }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByTestId("drawer-title");
  expect(router.state.location.search).toMatchObject({ posting: 4 });
  expect(api.callsTo("GET /api/v1/jobs/:id")[0]?.query.has("as_of")).toBe(false);
});
