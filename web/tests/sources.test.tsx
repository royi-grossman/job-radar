import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import type { RunOut, SourceOut } from "@/api/types";
import { createFakeApi } from "./support/fake-api";
import { sources } from "./support/fixtures";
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
  expect(cards[0]).toHaveTextContent("Waiting for review 2");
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
  expect(rows[0]).toHaveTextContent("error");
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
