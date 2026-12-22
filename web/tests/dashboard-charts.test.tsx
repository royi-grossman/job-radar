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
        published: Array.from({ length: 30 }, (_, index) => ({ date: day(index), count: index })),
        role_family: [
          { value: "backend", count: 12 },
          { value: "data", count: 5 },
        ],
        top_companies: [{ id: 10, name: "Acme", has_logo: false, count: 9 }],
      }),
  });
  renderApp({ path: "/", api });
  const roles = await screen.findByRole("list", { name: "Open tech roles by family" });
  expect(roles).toHaveTextContent("Backend");
  expect(roles).toHaveTextContent("12");
  expect(roles).toHaveTextContent("Data");
  expect(
    screen.getByRole("img", { name: "Roles published per day over the last 30 days" }),
  ).toBeInTheDocument();
  expect(screen.getByText("Roles published, last 30 days")).toBeInTheDocument();
  expect(
    screen.getByText("Greenhouse and Lever; Comeet gives no publish date"),
  ).toBeInTheDocument();
  const top = screen.getByRole("list", { name: "Companies with the most open roles" });
  expect(within(top).getByRole("link", { name: /Acme/ })).toHaveAttribute("href", "/companies/10");
});

test("the funnel shows the numbers the server counted", async () => {
  const api = createFakeApi({
    "GET /api/v1/dashboard/charts": () =>
      dashboardCharts({ funnel: { open: 8000, software: 2000, matches: 9 } }),
  });
  renderApp({ path: "/", api });
  const funnel = await screen.findByRole("list", { name: "Relevance funnel" });
  const stages = within(funnel).getAllByTestId("funnel-stage");
  expect(stages[0]).toHaveTextContent("Jobs found");
  expect(stages[0]).toHaveTextContent("8,000");
  expect(stages[1]).toHaveTextContent("Software roles");
  expect(stages[1]).toHaveTextContent("2,000");
  expect(stages[1]).toHaveTextContent("25%");
  expect(stages[2]).toHaveTextContent("Fit or unclear");
  expect(stages[2]).toHaveTextContent("9");
});

test("the family bars show only the software families", async () => {
  const api = createFakeApi({
    "GET /api/v1/dashboard/charts": () =>
      dashboardCharts({
        role_family: [
          { value: "other", count: 90 },
          { value: "generic", count: 40 },
          { value: "unknown", count: 30 },
          { value: "product", count: 20 },
          { value: "design", count: 15 },
          { value: "backend", count: 12 },
        ],
      }),
  });
  renderApp({ path: "/", api });
  const roles = await screen.findByRole("list", { name: "Open tech roles by family" });
  expect(roles).toHaveTextContent("Backend");
  for (const hidden of ["Other", "Generic", "Unknown", "Product", "Design"]) {
    expect(roles).not.toHaveTextContent(hidden);
  }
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
