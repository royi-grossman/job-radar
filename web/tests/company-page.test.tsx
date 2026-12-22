import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi, json } from "./support/fake-api";
import { companyDetail, companyRow, jobRow, jobsPage } from "./support/fixtures";
import { renderApp } from "./support/render";

const DETAIL = "GET /api/v1/companies/:id";

function apiWith(detail: ReturnType<typeof companyDetail>) {
  return createFakeApi({
    [DETAIL]: () => detail,
    "GET /api/v1/jobs": () => jobsPage([jobRow({ id: 5, title: "Platform Engineer" })]),
  });
}

test("the page shows the company, its open postings and its boards", async () => {
  const api = apiWith(
    companyDetail({
      boards: [
        {
          id: 1,
          ats: "greenhouse",
          token: "acme",
          status: "approved",
          tier: "A",
          found_by: "domain",
          match_score: 92.6,
          last_polled_at: null,
          last_error: null,
        },
      ],
    }),
  );
  renderApp({ path: "/companies/10", api });
  expect(await screen.findByTestId("company-title")).toHaveTextContent("Acme");
  expect(await screen.findByText("Platform Engineer")).toBeInTheDocument();
  expect(api.callsTo("GET /api/v1/jobs").at(-1)?.query.get("company_id")).toBe("10");
  const card = screen.getByTestId("board-card");
  expect(card).toHaveTextContent("Greenhouse");
  expect(card).toHaveTextContent("Approved");
  expect(card).toHaveTextContent("Never");
  expect(within(card).getByText("Name match").nextElementSibling).toHaveTextContent(/^93$/);
  expect(card).not.toHaveTextContent("token");
});

test("only http and https addresses become links", async () => {
  const api = apiWith(
    companyDetail({ domain: "acme.example", careers_url: "javascript:alert(1)" }),
  );
  renderApp({ path: "/companies/10", api });
  const website = await screen.findByRole("link", { name: /Website/ });
  expect(website).toHaveAttribute("href", "https://acme.example");
  expect(screen.queryByRole("link", { name: /Careers page/ })).not.toBeInTheDocument();
});

test("the change timeline is hidden when nothing changed and listed otherwise", async () => {
  const quiet = renderApp({ path: "/companies/10", api: apiWith(companyDetail()) });
  await screen.findByTestId("company-title");
  expect(screen.queryByTestId("change-timeline")).not.toBeInTheDocument();
  quiet.unmount();

  const changes = [
    {
      field: "size",
      old_value: "s",
      new_value: "m",
      source: "dataset",
      at: "2026-12-10T08:00:00Z",
    },
  ];
  renderApp({ path: "/companies/10", api: apiWith(companyDetail({ changes })) });
  const timeline = await screen.findByTestId("change-timeline");
  expect(timeline).toHaveTextContent("size");
  expect(timeline).toHaveTextContent("m");
});

test("an unknown company shows a not-found state", async () => {
  const api = createFakeApi({ [DETAIL]: () => json({ detail: "not found" }, 404) });
  renderApp({ path: "/companies/999", api });
  expect(await screen.findByRole("heading", { name: "Company not found" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "All companies" })).toBeInTheDocument();
});

test("an id that is not a number shows the same state without a request", async () => {
  const api = createFakeApi();
  renderApp({ path: "/companies/abc", api });
  expect(await screen.findByRole("heading", { name: "Company not found" })).toBeInTheDocument();
  expect(api.callsTo(DETAIL)).toHaveLength(0);
});

test("the star watches the company", async () => {
  let watched = false;
  const api = createFakeApi({
    [DETAIL]: () => companyDetail({ watched }),
    "GET /api/v1/jobs": () => jobsPage([]),
    "PUT /api/v1/companies/:id/watch": () => {
      watched = true;
      return { id: 10, watched };
    },
  });
  const { user } = renderApp({ path: "/companies/10", api });
  await user.click(await screen.findByRole("button", { name: "Watch Acme" }));
  expect(api.callsTo("PUT /api/v1/companies/:id/watch")[0]?.body).toEqual({ watched: true });
  expect(await screen.findByRole("button", { name: "Stop watching Acme" })).toBeInTheDocument();
});

test("a company name in the list opens its page", async () => {
  const api = createFakeApi({
    "GET /api/v1/companies": () => ({ items: [companyRow()], next_cursor: null }),
    [DETAIL]: () => companyDetail(),
  });
  const { router, user } = renderApp({ path: "/companies", api });
  const row = await screen.findByTestId("company-row");
  await user.click(within(row).getByRole("link", { name: "Acme" }));
  expect(await screen.findByTestId("company-title")).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/companies/10");
});
