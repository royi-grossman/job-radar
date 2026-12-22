import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import type { RunOut, SourceOut } from "@/api/types";
import { createFakeApi } from "./support/fake-api";
import { companiesSummary, sources } from "./support/fixtures";
import { renderApp } from "./support/render";

function source(overrides: Partial<SourceOut> = {}): SourceOut {
  return {
    key: "greenhouse",
    boards: { approved: 4, pending_review: 2 },
    postings_open: 120,
    postings_israel: 80,
    runs: 30,
    failures: 1,
    last_run_at: "2026-12-14T10:00:00Z",
    last_ok_at: "2026-12-14T10:00:00Z",
    last_error: null,
    items_new: 7,
    ...overrides,
  };
}

function run(overrides: Partial<RunOut> = {}): RunOut {
  return {
    id: 1,
    source: "greenhouse",
    company_name: "Acme",
    status: "ok",
    http_status: 200,
    items_new: 2,
    started_at: "2026-12-14T10:00:00Z",
    duration_ms: 350,
    error: null,
    ...overrides,
  };
}

test("each source gets a card with its health, counts and board statuses", async () => {
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({
        sources: [
          source(),
          source({
            key: "lever",
            runs: 0,
            failures: 0,
            last_run_at: null,
            last_ok_at: null,
            boards: {},
          }),
          source({
            key: "comeet",
            last_error: "HTTP 429",
            last_ok_at: "2026-12-13T10:00:00Z",
          }),
        ],
      }),
  });
  renderApp({ path: "/sources", api });
  const cards = await screen.findAllByTestId("source-card");
  expect(cards.map((card) => card.getAttribute("data-source"))).toEqual([
    "greenhouse",
    "lever",
    "comeet",
  ]);
  const health = cards.map((card) => within(card).getByTestId("source-health"));
  expect(health.map((chip) => chip.getAttribute("data-health"))).toEqual([
    "healthy",
    "idle",
    "failing",
  ]);
  expect(cards[0]).toHaveTextContent("Greenhouse");
  expect(cards[0]).toHaveTextContent("Approved 4");
  expect(cards[0]).toHaveTextContent("Waiting for a check 2");
  expect(cards[2]).toHaveTextContent("HTTP 429");
});

test("recent runs and event counts are listed", async () => {
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({
        sources: [source()],
        recent_runs: [
          run({ id: 2, status: "error", http_status: 500, error: "boom", company_name: null }),
          run({ id: 1 }),
        ],
        events: [{ topic: "posting.new", waiting: 3, sent: 40 }],
      }),
  });
  renderApp({ path: "/sources", api });
  const rows = await screen.findAllByTestId("run-row");
  expect(rows).toHaveLength(2);
  expect(rows[0]).toHaveTextContent("Error");
  expect(rows[0]).toHaveTextContent("boom");
  expect(rows[1]).toHaveTextContent("350 ms");
  const topic = screen.getByTestId("event-topic");
  expect(topic).toHaveTextContent("posting.new");
  expect(topic).toHaveTextContent("3");
  expect(topic).toHaveTextContent("40");
  expect(screen.getByRole("img", { name: /Greenhouse/ })).toHaveTextContent("");
});

test("without data the screen says so", async () => {
  renderApp({ path: "/sources" });
  expect(await screen.findByText("No runs recorded yet.")).toBeInTheDocument();
  expect(screen.getByText("No events yet.")).toBeInTheDocument();
});

test("a 304 counts as a success and every status has a readable label", async () => {
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({
        sources: [source()],
        recent_runs: [
          run({ id: 3, status: "not_modified", http_status: 304 }),
          run({ id: 2, status: "failed", http_status: 404, error: "HTTP 404" }),
          run({ id: 1 }),
        ],
      }),
  });
  renderApp({ path: "/sources", api });
  const rows = await screen.findAllByTestId("run-row");
  expect(rows[0]).toHaveTextContent("Not modified");
  expect(rows[0]).not.toHaveTextContent("not_modified");
  expect(rows[1]).toHaveTextContent("Failed");
  const strip = screen.getByRole("img", { name: /Greenhouse/ });
  expect(strip.parentElement).toHaveTextContent("2 ok · 1 error");
});

test("the duration column is hidden while every duration is zero", async () => {
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({
        sources: [source()],
        recent_runs: [run({ duration_ms: 0 }), run({ id: 2, duration_ms: 0 })],
      }),
  });
  renderApp({ path: "/sources", api });
  await screen.findAllByTestId("run-row");
  expect(screen.queryByRole("columnheader", { name: "Took" })).not.toBeInTheDocument();
});

test("some failing boards beside a recent success is degraded, not failing", async () => {
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({
        sources: [
          source({
            key: "lever",
            failures: 5,
            last_error: "HTTP 404",
            last_run_at: "2026-12-14T10:00:05Z",
            last_ok_at: "2026-12-14T10:00:00Z",
          }),
        ],
      }),
  });
  renderApp({ path: "/sources", api });
  const chip = await screen.findByTestId("source-health");
  expect(chip).toHaveAttribute("data-health", "degraded");
  expect(chip).toHaveTextContent("Degraded");
});

test("the company dataset card shows companies and last sync only", async () => {
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({ sources: [source({ key: "techmap", postings_open: 0, runs: 1, items_new: 90 })] }),
    "GET /api/v1/companies/summary": () => companiesSummary({ total: 1234 }),
  });
  renderApp({ path: "/sources", api });
  const card = await screen.findByTestId("source-card");
  expect(await within(card).findByText("Companies")).toBeInTheDocument();
  expect(card).toHaveTextContent("Last sync");
  expect(card).not.toHaveTextContent("Runs");
  expect(card).not.toHaveTextContent("Open postings");
});

test("the runs table shows ten rows until asked for all", async () => {
  const runs = Array.from({ length: 14 }, (_, index) => run({ id: index + 1 }));
  const api = createFakeApi({
    "GET /api/v1/sources": () =>
      sources({
        sources: [source()],
        recent_runs: runs,
        events: [{ topic: "posting.new", waiting: 0, sent: 1 }],
      }),
  });
  const { user } = renderApp({ path: "/sources", api });
  expect(await screen.findAllByTestId("run-row")).toHaveLength(10);
  await user.click(screen.getByRole("button", { name: "Show all 14 runs" }));
  expect(screen.getAllByTestId("run-row")).toHaveLength(14);
  const topic = screen.getByTestId("event-topic");
  const table = screen.getByRole("table", { name: "Recent runs" });
  expect(topic.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});
