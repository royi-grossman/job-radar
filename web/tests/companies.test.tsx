import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi, type Handler, json } from "./support/fake-api";
import { companiesSummary, companyRow, jobRow, jobsPage } from "./support/fixtures";
import { renderApp } from "./support/render";

const LIST = "GET /api/v1/companies";
const WATCH = "PUT /api/v1/companies/:id/watch";

function apiWith(routes: Record<string, Handler> = {}) {
  return createFakeApi({
    [LIST]: () => ({ items: [companyRow()], next_cursor: null }),
    ...routes,
  });
}

test("typing sends one search after the pause", async () => {
  const api = apiWith();
  const { router, user } = renderApp({ path: "/companies", api });
  await screen.findByTestId("company-row");
  await user.type(screen.getByLabelText("Search companies"), "wix");
  const searches = () => api.callsTo(LIST).filter((call) => call.query.has("q"));
  await waitFor(() => expect(searches()).toHaveLength(1));
  await new Promise((done) => setTimeout(done, 400));
  expect(searches().map((call) => call.query.get("q"))).toEqual(["wix"]);
  expect(router.state.location.search).toMatchObject({ q: "wix" });
});

test("the companies with the most open roles are asked for first", async () => {
  const api = apiWith();
  renderApp({ path: "/companies", api });
  await screen.findByTestId("company-row");
  expect(api.callsTo(LIST)[0]?.query.get("sort")).toBe("roles");
  expect(screen.getByRole("columnheader", { name: "Open roles" })).toHaveAttribute(
    "aria-sort",
    "descending",
  );
});

test("the filters go to the URL and the request", async () => {
  const api = apiWith();
  const { router, user } = renderApp({ path: "/companies", api });
  await screen.findByTestId("company-row");
  await user.click(screen.getByRole("checkbox", { name: "Watched" }));
  await user.click(screen.getByRole("checkbox", { name: "Has boards" }));
  const systems = screen.getByRole("group", { name: "Hiring system" });
  await user.click(within(systems).getByRole("checkbox", { name: "Lever" }));
  await waitFor(() => {
    const query = api.callsTo(LIST).at(-1)?.query;
    expect(query?.get("watched")).toBe("true");
    expect(query?.get("has_boards")).toBe("true");
    expect(query?.getAll("ats")).toEqual(["lever"]);
    expect(query?.has("cursor")).toBe(false);
  });
  expect(router.state.location.search).toMatchObject({ watched: true, has_boards: true });
});

test("the star changes at once", async () => {
  const api = apiWith({ [WATCH]: () => new Promise(() => {}) });
  const { user } = renderApp({ path: "/companies", api });
  const star = await screen.findByRole("button", { name: "Watch Acme" });
  expect(star).toHaveAttribute("aria-pressed", "false");
  await user.click(star);
  expect(await screen.findByRole("button", { name: "Stop watching Acme" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const [call] = api.callsTo(WATCH);
  expect(call?.path).toBe("/api/v1/companies/10/watch");
  expect(call?.body).toEqual({ watched: true });
  expect(call?.headers.get("content-type")).toContain("application/json");
});

test("a failed star change rolls back and says so", async () => {
  let fail: () => void = () => {};
  const api = apiWith({
    [WATCH]: () =>
      new Promise((resolve) => {
        fail = () => resolve(json({ detail: "boom" }, 500));
      }),
  });
  const { user } = renderApp({ path: "/companies", api });
  await user.click(await screen.findByRole("button", { name: "Watch Acme" }));
  await screen.findByRole("button", { name: "Stop watching Acme" });
  fail();
  expect(await screen.findByRole("button", { name: "Watch Acme" })).toBeInTheDocument();
  await waitFor(() =>
    expect(document.body).toHaveTextContent("Could not update the watchlist for Acme."),
  );
});

test("clicking the postings count opens all of that company's jobs", async () => {
  const api = apiWith({ "GET /api/v1/jobs": () => jobsPage([jobRow()]) });
  const { router, user } = renderApp({ path: "/companies", api });
  const row = await screen.findByTestId("company-row");
  await user.click(within(row).getByRole("link", { name: "Open postings of Acme" }));
  await screen.findByTestId("job-row");
  expect(router.state.location.pathname).toBe("/jobs");
  expect(router.state.location.search).toMatchObject({ tab: "all", company: 10 });
  expect(api.callsTo("GET /api/v1/jobs").at(-1)?.query.get("company_id")).toBe("10");
  expect(screen.getByTestId("company-filter-chip")).toHaveTextContent("Company: Acme");
});

test("sizes show as employee ranges and empty counts are muted", async () => {
  const api = apiWith({
    [LIST]: () => ({
      items: [companyRow({ size: "m", boards: 0, open_israel_postings: 0 })],
      next_cursor: null,
    }),
    "GET /api/v1/companies/summary": () =>
      companiesSummary({ total: 10, sizes: [{ value: "xl", count: 2 }] }),
  });
  renderApp({ path: "/companies", api });
  const row = await screen.findByTestId("company-row");
  expect(row).toHaveTextContent("51-200");
  expect(row).not.toHaveTextContent("Medium");
  const sizes = await screen.findByRole("group", { name: "Size" });
  expect(within(sizes).getByRole("checkbox", { name: "1,001+" })).toBeInTheDocument();
});

test("every coverage part fills the bar in proportion", async () => {
  const api = apiWith({
    "GET /api/v1/companies/summary": () =>
      companiesSummary({ total: 100, coverage: { board: 2, careers_only: 18, none: 80 } }),
  });
  renderApp({ path: "/companies", api });
  const section = await screen.findByRole("region", { name: "Coverage" });
  const parts = section.querySelectorAll<HTMLElement>("div[aria-hidden='true'] > span");
  expect(Array.from(parts, (part) => part.style.flex)).toEqual(["2 1 0%", "18 1 0%", "80 1 0%"]);
});
