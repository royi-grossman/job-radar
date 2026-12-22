import { QueryClient } from "@tanstack/react-query";
import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { JobRow } from "@/api/types";
import { createLiveController } from "@/live/controller";
import { handleLiveEvent } from "@/live/events";
import { createFeedStore } from "@/live/feed";
import { createFakeApi } from "./support/fake-api";
import { jobDrawer, jobRow } from "./support/fixtures";
import { renderApp } from "./support/render";

afterEach(() => {
  vi.useRealTimers();
});

interface Pending {
  id: number;
  resolve(row: JobRow): void;
  reject(error: Error): void;
}

/** A feed whose fetches finish only when the test says so. */
function pendingFeed() {
  const pending: Pending[] = [];
  const fetchPosting = vi.fn(
    (id: number) =>
      new Promise<JobRow>((resolve, reject) => {
        pending.push({ id, resolve, reject });
      }),
  );
  return { feed: createFeedStore({ fetchPosting }), fetchPosting, pending };
}

const flush = () => new Promise((done) => setTimeout(done, 0));

async function finish(pending: Pending[], id: number, row: Partial<JobRow> = {}) {
  const entry = pending.find((candidate) => candidate.id === id);
  expect(entry).toBeDefined();
  pending.splice(pending.indexOf(entry as Pending), 1);
  entry?.resolve(jobRow({ id, ...row }));
  await flush();
}

const ids = (feed: ReturnType<typeof createFeedStore>) =>
  feed.entries().map((entry) => entry.posting.id);

test("new items take their place in the order they were announced", async () => {
  const { feed, pending } = pendingFeed();
  feed.add(1);
  feed.add(2);
  await finish(pending, 2);
  await finish(pending, 1);
  expect(ids(feed)).toEqual([2, 1]);
});

test("a repeated id is ignored", async () => {
  const { feed, fetchPosting, pending } = pendingFeed();
  feed.add(1);
  feed.add(1);
  await finish(pending, 1);
  feed.add(1);
  await flush();
  expect(fetchPosting).toHaveBeenCalledTimes(1);
  expect(ids(feed)).toEqual([1]);
});

test("at most four postings are fetched at once", async () => {
  const { feed, fetchPosting, pending } = pendingFeed();
  for (let id = 1; id <= 10; id += 1) {
    feed.add(id);
  }
  await flush();
  expect(fetchPosting).toHaveBeenCalledTimes(4);
  await finish(pending, 1);
  expect(fetchPosting).toHaveBeenCalledTimes(5);
  expect(pending).toHaveLength(4);
});

test("the feed keeps the newest fifty", async () => {
  const feed = createFeedStore({ fetchPosting: async (id) => jobRow({ id }) });
  feed.seed([jobRow({ id: 1000 })]);
  for (let id = 1; id <= 60; id += 1) {
    feed.add(id);
    await flush();
  }
  expect(ids(feed)).toEqual(Array.from({ length: 50 }, (_, index) => 60 - index));
});

test("a failed fetch leaves nothing behind", async () => {
  const { feed, pending } = pendingFeed();
  feed.add(1);
  await flush();
  pending[0]?.reject(new Error("gone"));
  await flush();
  expect(feed.entries()).toEqual([]);
});

test("a refresh fetches a shown item again and ignores unknown ones", async () => {
  const { feed, fetchPosting, pending } = pendingFeed();
  feed.add(1);
  await finish(pending, 1, { facts_missing: true });
  feed.refresh(99);
  feed.refresh(1);
  await finish(pending, 1, { facts_missing: false });
  expect(fetchPosting).toHaveBeenCalledTimes(2);
  expect(feed.entries()[0]?.posting.facts_missing).toBe(false);
});

test("topics map to what they make stale", () => {
  const posting = JSON.stringify({ posting_id: 5 });
  expect(handleLiveEvent("posting.discovered", posting)).toEqual(
    expect.arrayContaining([
      { type: "stale", target: "jobs" },
      { type: "stale", target: "dashboard" },
      { type: "feed-add", postingId: 5 },
    ]),
  );
  expect(handleLiveEvent("posting.classified", posting)).toEqual(
    expect.arrayContaining([{ type: "feed-refresh", postingId: 5 }]),
  );
  expect(handleLiveEvent("source.run", "{}")).toEqual([{ type: "stale", target: "dashboard" }]);
  expect(handleLiveEvent("company.changed", "{}")).toEqual([
    { type: "stale", target: "companies" },
  ]);
  expect(handleLiveEvent("something.else", "{}")).toEqual([]);
  expect(handleLiveEvent("posting.discovered", "{oops")).toEqual([{ type: "malformed" }]);
  expect(handleLiveEvent("posting.discovered", "[]")).toEqual([{ type: "malformed" }]);
  expect(handleLiveEvent("posting.discovered", '{"posting_id":"5"}')).toEqual([
    { type: "malformed" },
  ]);
});

function controllerWithSpies() {
  vi.useFakeTimers();
  const queryClient = new QueryClient();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const feed = createFeedStore({ fetchPosting: () => new Promise<JobRow>(() => {}) });
  const add = vi.spyOn(feed, "add");
  const refresh = vi.spyOn(feed, "refresh");
  const controller = createLiveController({ queryClient, feed });
  /** The first part of every invalidated key, sorted. */
  const invalidated = () =>
    invalidate.mock.calls.map(([filters]) => String(filters?.queryKey?.[0])).sort();
  return { controller, invalidate, invalidated, add, refresh };
}

test("a burst of posting events refreshes the lists and dashboard once", () => {
  const { controller, invalidated, add } = controllerWithSpies();
  for (let id = 1; id <= 100; id += 1) {
    const topic = id % 2 === 0 ? "posting.classified" : "posting.discovered";
    controller.onEvent(topic, JSON.stringify({ posting_id: id }));
    vi.advanceTimersByTime(10);
  }
  vi.advanceTimersByTime(20_000);
  expect(invalidated()).toEqual(["dashboard", "dashboard-charts", "jobs"]);
  expect(add).toHaveBeenCalledTimes(50);
});

test("an endless stream of events still refreshes", () => {
  const { controller, invalidated } = controllerWithSpies();
  for (let second = 0; second < 15; second += 1) {
    controller.onEvent("source.run", "{}");
    vi.advanceTimersByTime(1000);
  }
  expect(invalidated()).toContain("dashboard");
});

test("a source run refreshes only the dashboard", () => {
  const { controller, invalidated } = controllerWithSpies();
  controller.onEvent("source.run", "{}");
  vi.advanceTimersByTime(20_000);
  expect(invalidated()).toEqual(["dashboard", "dashboard-charts"]);
});

test("a company change refreshes only companies", () => {
  const { controller, invalidated } = controllerWithSpies();
  controller.onEvent("company.changed", "{}");
  vi.advanceTimersByTime(20_000);
  expect(invalidated()).toEqual(["companies"]);
});

test("reconnecting after an error refreshes everything, a first connection nothing", () => {
  const { controller, invalidated } = controllerWithSpies();
  controller.onOpen();
  expect(invalidated()).toEqual([]);
  controller.onError(false);
  expect(controller.status()).toBe("reconnecting");
  controller.onOpen();
  expect(controller.status()).toBe("live");
  expect(invalidated()).toEqual([
    "companies",
    "dashboard",
    "dashboard-charts",
    "feed-seed",
    "jobs",
  ]);
});

test("unknown topics and bad data change nothing and warn once", () => {
  const { controller, invalidate, add, refresh } = controllerWithSpies();
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  controller.onEvent("something.else", "{}");
  controller.onEvent("posting.discovered", "{oops");
  controller.onEvent("posting.classified", "null");
  vi.advanceTimersByTime(20_000);
  expect(invalidate).not.toHaveBeenCalled();
  expect(add).not.toHaveBeenCalled();
  expect(refresh).not.toHaveBeenCalled();
  expect(warn).toHaveBeenCalledTimes(1);
});

test("the app opens one stream and shows its state", async () => {
  const { events, user } = renderApp({ path: "/" });
  await screen.findByTestId("live-status");
  await waitFor(() => expect(events.sources).toHaveLength(1));
  expect(events.current().url).toBe("/api/events");
  const status = screen.getByTestId("live-status");

  act(() => events.current().open());
  await waitFor(() => expect(status).toHaveAttribute("data-status", "live"));
  act(() => events.current().fail());
  await waitFor(() => expect(status).toHaveAttribute("data-status", "reconnecting"));
  act(() => events.current().fail(true));
  await waitFor(() => expect(status).toHaveAttribute("data-status", "offline"));

  await user.click(screen.getByRole("link", { name: "Jobs" }));
  await screen.findByRole("tablist");
  expect(events.sources).toHaveLength(1);
});

test("a discovered posting enters the feed and changes chip once classified", async () => {
  let classified = false;
  const api = createFakeApi({
    "GET /api/v1/jobs/:id": () =>
      jobDrawer({
        id: 7,
        title: "Fresh posting",
        facts_missing: !classified,
        verdict: classified ? "fit" : "unknown",
      }),
  });
  const { events } = renderApp({ path: "/", api });
  await screen.findByText("No postings yet.");

  act(() => events.current().emit("posting.discovered", { posting_id: 7 }));
  const item = await screen.findByTestId("feed-item");
  expect(item).toHaveAttribute("data-posting-id", "7");
  expect(item).toHaveAttribute("data-enter", "slide");
  expect(item).toHaveTextContent("Fresh posting");
  expect(item).toHaveTextContent("Acme");
  expect(within(item).getByTestId("ats-badge")).toHaveTextContent("Greenhouse");
  expect(within(item).getByTestId("verdict-chip")).toHaveTextContent("Unclassified");

  classified = true;
  act(() => events.current().emit("posting.classified", { posting_id: 7 }));
  await waitFor(() =>
    expect(within(screen.getByTestId("feed-item")).getByTestId("verdict-chip")).toHaveTextContent(
      "Fit",
    ),
  );
  expect(screen.getAllByTestId("feed-item")).toHaveLength(1);
});

test("a profile change marks jobs, dashboard, companies and the profile stale", () => {
  expect(handleLiveEvent("profile.changed", "{}")).toEqual([
    { type: "stale", target: "jobs" },
    { type: "stale", target: "dashboard" },
    { type: "stale", target: "companies" },
    { type: "stale", target: "profile" },
  ]);
  expect(handleLiveEvent("profile.changed", "{oops")).toEqual([{ type: "malformed" }]);
});

test("a profile change refreshes the profile query along with the other screens", () => {
  const { controller, invalidated } = controllerWithSpies();
  controller.onEvent("profile.changed", "{}");
  vi.advanceTimersByTime(20_000);
  expect(invalidated()).toEqual(["companies", "dashboard", "dashboard-charts", "jobs", "profile"]);
});
