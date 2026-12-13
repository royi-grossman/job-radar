import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";
import type { JobRow } from "@/api/types";
import { createFakeApi, type FakeApi } from "./support/fake-api";
import { jobRow, jobsPage } from "./support/fixtures";
import { renderApp } from "./support/render";
import { scrollList } from "./support/scroll";

const LIST = "GET /api/v1/jobs";

function apiWith(rows: JobRow[]): FakeApi {
  return createFakeApi({ [LIST]: () => jobsPage(rows) });
}

const lastQuery = (api: FakeApi) => api.callsTo(LIST).at(-1)?.query;

function rowsFrom(first: number, count: number): JobRow[] {
  return Array.from({ length: count }, (_, index) =>
    jobRow({ id: first + index, title: `Posting ${first + index}` }),
  );
}

test("the For me tab is the default", async () => {
  const api = apiWith([jobRow()]);
  const { router } = renderApp({ path: "/jobs", api });
  await screen.findByTestId("job-row");
  expect(screen.getByRole("tab", { name: "For me" })).toHaveAttribute("aria-selected", "true");
  expect(lastQuery(api)?.get("tab")).toBe("for_me");
  expect(lastQuery(api)?.has("cursor")).toBe(false);
  expect(router.state.location.search).not.toHaveProperty("tab");
});

test("the URL's tab, filters and sort are what gets requested", async () => {
  const api = apiWith([jobRow()]);
  renderApp({
    path:
      "/jobs?tab=all&verdict=fit&role_family=backend&ats=lever&company=10" +
      "&seen_since=2026-12-01&seen_until=2026-12-10&include_closed=true&include_abroad=true" +
      "&sort=date&order=asc",
    api,
  });
  await screen.findByTestId("job-row");
  const query = lastQuery(api);
  expect(query?.get("tab")).toBe("all");
  expect(query?.getAll("verdict")).toEqual(["fit"]);
  expect(query?.getAll("role_family")).toEqual(["backend"]);
  expect(query?.getAll("ats")).toEqual(["lever"]);
  expect(query?.get("company_id")).toBe("10");
  expect(query?.get("seen_since")).toBe("2026-12-01");
  expect(query?.get("seen_until")).toBe("2026-12-10");
  expect(query?.get("include_closed")).toBe("true");
  expect(query?.get("include_abroad")).toBe("true");
  expect(query?.get("sort")).toBe("date");
  expect(query?.get("order")).toBe("asc");
  expect(query?.has("cursor")).toBe(false);
  expect(screen.getByRole("tab", { name: "All" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByTestId("company-filter-chip")).toHaveTextContent("Company: Acme");
});

test("changing the tab and filters updates the URL and starts from the first page", async () => {
  const api = createFakeApi({ [LIST]: () => jobsPage([jobRow()], "next-page") });
  const { router, user } = renderApp({ path: "/jobs", api });
  await screen.findByTestId("job-row");

  const expectFirstPage = async (key: string, value: string) => {
    await waitFor(() =>
      expect(
        api
          .callsTo(LIST)
          .some((call) => call.query.getAll(key).includes(value) && !call.query.has("cursor")),
      ).toBe(true),
    );
  };

  await user.click(screen.getByRole("tab", { name: "Watchlist" }));
  await expectFirstPage("tab", "watchlist");
  expect(router.state.location.search).toMatchObject({ tab: "watchlist" });

  const verdicts = screen.getByRole("group", { name: "Verdict" });
  await user.click(within(verdicts).getByRole("checkbox", { name: "Fit" }));
  await expectFirstPage("verdict", "fit");
  await user.click(within(verdicts).getByRole("checkbox", { name: "Unclear" }));
  await expectFirstPage("verdict", "unknown");
  expect(lastQuery(api)?.getAll("verdict").sort()).toEqual(["fit", "unknown"]);
  expect(router.state.location.search).toHaveProperty("verdict");

  await user.click(screen.getByText("Role family", { selector: "summary" }));
  await user.click(screen.getByRole("checkbox", { name: "DevOps" }));
  await expectFirstPage("role_family", "devops");

  const systems = screen.getByRole("group", { name: "Hiring system" });
  await user.click(within(systems).getByRole("checkbox", { name: "Comeet" }));
  await expectFirstPage("ats", "comeet");

  fireEvent.change(screen.getByLabelText("Seen since"), { target: { value: "2026-12-01" } });
  await expectFirstPage("seen_since", "2026-12-01");
  fireEvent.change(screen.getByLabelText("Seen until"), { target: { value: "2026-12-12" } });
  await expectFirstPage("seen_until", "2026-12-12");

  await user.click(screen.getByRole("checkbox", { name: "Include closed" }));
  await expectFirstPage("include_closed", "true");
  await user.click(screen.getByRole("checkbox", { name: "Include abroad" }));
  await expectFirstPage("include_abroad", "true");
  expect(router.state.location.search).toMatchObject({
    include_closed: true,
    include_abroad: true,
    seen_since: "2026-12-01",
    seen_until: "2026-12-12",
  });
});

test("column headers set the sort and flip the order", async () => {
  const api = apiWith([jobRow()]);
  const { router, user } = renderApp({ path: "/jobs", api });
  await screen.findByTestId("job-row");
  expect(screen.getByRole("columnheader", { name: /Score/ })).toHaveAttribute(
    "aria-sort",
    "descending",
  );

  await user.click(screen.getByRole("button", { name: "Company" }));
  await waitFor(() => expect(lastQuery(api)?.get("sort")).toBe("company"));
  expect(router.state.location.search).toMatchObject({ sort: "company" });
  expect(lastQuery(api)?.has("cursor")).toBe(false);

  await user.click(screen.getByRole("button", { name: "Company" }));
  await waitFor(() => expect(lastQuery(api)?.has("order")).toBe(true));
  expect(router.state.location.search).toHaveProperty("order");
  expect(lastQuery(api)?.get("sort")).toBe("company");
});

test("removing the company chip drops the filter", async () => {
  const api = apiWith([jobRow()]);
  const { router, user } = renderApp({ path: "/jobs?tab=all&company=10", api });
  await screen.findByTestId("job-row");
  await user.click(screen.getByRole("button", { name: "Remove company filter" }));
  await waitFor(() => expect(lastQuery(api)?.has("company_id")).toBe(false));
  expect(router.state.location.search).not.toHaveProperty("company");
});

test("scrolling to the end asks for the next page once and stops at the last one", async () => {
  const api = createFakeApi({
    [LIST]: (call) =>
      call.query.get("cursor") === "page-2"
        ? jobsPage(rowsFrom(51, 50))
        : jobsPage(rowsFrom(1, 50), "page-2"),
  });
  renderApp({ path: "/jobs?tab=all", api });
  await screen.findByText("Posting 1");
  const nextPages = () => api.callsTo(LIST).filter((call) => call.query.has("cursor"));

  scrollList(100_000);
  await waitFor(() => expect(nextPages()).toHaveLength(1));
  expect(nextPages()[0]?.query.get("cursor")).toBe("page-2");

  scrollList(100_000);
  scrollList(200_000);
  await screen.findByText("Posting 100");
  scrollList(300_000);
  await new Promise((done) => setTimeout(done, 100));
  expect(nextPages()).toHaveLength(1);
});

test("a next page still loading is not requested again", async () => {
  const api = createFakeApi({
    [LIST]: (call) =>
      call.query.has("cursor") ? new Promise(() => {}) : jobsPage(rowsFrom(1, 50), "page-2"),
  });
  renderApp({ path: "/jobs?tab=all", api });
  await screen.findByText("Posting 1");
  const nextPages = () => api.callsTo(LIST).filter((call) => call.query.has("cursor"));
  scrollList(100_000);
  await waitFor(() => expect(nextPages()).toHaveLength(1));
  scrollList(0);
  scrollList(100_000);
  await new Promise((done) => setTimeout(done, 100));
  expect(nextPages()).toHaveLength(1);
});

test("watchlist rows say why they are listed", async () => {
  const api = apiWith([
    jobRow({ id: 1, watch_reasons: ["company"] }),
    jobRow({ id: 2, watch_reasons: ["posting"] }),
    jobRow({ id: 3, watch_reasons: ["company", "posting"] }),
  ]);
  renderApp({ path: "/jobs?tab=watchlist", api });
  const rows = await screen.findAllByTestId("job-row");
  const reasons = rows.map((row) =>
    within(row)
      .getAllByTestId("reason-chip")
      .map((chip) => chip.textContent),
  );
  expect(reasons).toEqual([
    ["Watched company"],
    ["Added by hand"],
    ["Watched company", "Added by hand"],
  ]);
});

test("verdict chips name the verdict, or say the posting is unclassified", async () => {
  const api = apiWith([
    jobRow({ id: 1, verdict: "unknown", facts_missing: true, method: null, min_years: null }),
    jobRow({ id: 2, verdict: "unknown" }),
    jobRow({ id: 3, verdict: "unfit" }),
    jobRow({ id: 4, verdict: "fit", method: "none", closed: true }),
  ]);
  renderApp({ path: "/jobs?tab=all", api });
  const rows = await screen.findAllByTestId("job-row");
  const chips = rows.map((row) => within(row).getByTestId("verdict-chip").textContent);
  expect(chips).toEqual(["Unclassified", "Unclear", "Not a fit", "Fit"]);
  const [unclassified, , , closed] = rows as [HTMLElement, HTMLElement, HTMLElement, HTMLElement];
  expect(unclassified).not.toHaveTextContent("Unclear");
  expect(unclassified).toHaveTextContent("—");
  expect(within(closed).getByTestId("needs-look-chip")).toHaveTextContent("Needs a look");
  expect(within(closed).getByTestId("closed-chip")).toHaveTextContent("Closed");
  expect(within(unclassified).queryByTestId("closed-chip")).toBeNull();
});

test("an empty list says so", async () => {
  renderApp({ path: "/jobs" });
  expect(await screen.findByText("No postings match.")).toBeInTheDocument();
});
