import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "./support/fake-api";
import { dashboardCharts } from "./support/fixtures";
import { renderApp } from "./support/render";

const day = (index: number) => `2026-11-${String(index + 1).padStart(2, "0")}`;

test("the charts show their numbers as text", async () => {
  const api = createFakeApi({
    "GET /api/v1/dashboard/charts": () =>
      dashboardCharts({
        first_seen: Array.from({ length: 30 }, (_, index) => ({ date: day(index), count: index })),
        role_family: [
          { value: "backend", count: 12 },
          { value: "data", count: 5 },
        ],
        verdict: [
          { value: "fit", count: 6 },
          { value: "unknown", count: 3 },
          { value: "unfit", count: 1 },
        ],
        top_companies: [{ id: 10, name: "Acme", has_logo: false, count: 9 }],
      }),
  });
  renderApp({ path: "/", api });
  const roles = await screen.findByRole("list", { name: "Open roles by family" });
  expect(roles).toHaveTextContent("Backend");
  expect(roles).toHaveTextContent("12");
  expect(roles).toHaveTextContent("Data");
  const legend = screen.getByText("Not a fit").closest("li") as HTMLElement;
  expect(legend).toHaveTextContent("1");
  expect(legend).toHaveTextContent("10%");
  expect(
    screen.getByRole("img", { name: "New postings per day over the last 30 days" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Open roles by verdict" })).toBeInTheDocument();
  const top = screen.getByRole("list", { name: "Companies with the most open roles" });
  expect(within(top).getByRole("link", { name: /Acme/ })).toHaveAttribute("href", "/companies/10");
});

test("a role family bar opens the jobs of that family", async () => {
  const api = createFakeApi({
    "GET /api/v1/dashboard/charts": () =>
      dashboardCharts({ role_family: [{ value: "backend", count: 12 }] }),
  });
  const { router, user } = renderApp({ path: "/", api });
  await user.click(await screen.findByRole("button", { name: /Backend/ }));
  await screen.findByRole("heading", { name: "Jobs" });
  expect(router.state.location.search).toMatchObject({ tab: "all", role_family: ["backend"] });
});

test("empty charts say so", async () => {
  renderApp({ path: "/" });
  expect(await screen.findByText("Nothing to chart yet.")).toBeInTheDocument();
});
