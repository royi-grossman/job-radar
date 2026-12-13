import { expect, test, vi } from "vitest";
import type { JobRow } from "@/api/types";
import { createFeedStore } from "@/live/feed";
import { jobRow } from "../support/fixtures";

test("a refresh during a fetch fetches once more", async () => {
  const resolvers: ((row: JobRow) => void)[] = [];
  const fetchPosting = vi.fn(() => new Promise<JobRow>((resolve) => resolvers.push(resolve)));
  const feed = createFeedStore({ fetchPosting });

  feed.add(1);
  feed.refresh(1);
  expect(fetchPosting).toHaveBeenCalledTimes(1);

  resolvers[0]?.(jobRow({ verdict: "unknown" }));
  await vi.waitFor(() => expect(fetchPosting).toHaveBeenCalledTimes(2));
  resolvers[1]?.(jobRow({ verdict: "fit" }));
  await vi.waitFor(() => expect(feed.entries()[0]?.posting.verdict).toBe("fit"));
});

test("seeding again keeps arrivals on top and puts newer rows above older ones", async () => {
  const feed = createFeedStore({ fetchPosting: async (id) => jobRow({ id }) });
  feed.seed([jobRow({ id: 1 })]);
  feed.add(9);
  await vi.waitFor(() => expect(feed.entries()).toHaveLength(2));

  feed.seed([jobRow({ id: 2 }), jobRow({ id: 1 })]);

  expect(feed.entries().map((entry) => entry.posting.id)).toEqual([9, 2, 1]);
});

test("seeding again updates known postings and puts newer ones above older arrivals", async () => {
  const at = (hour: number) => `2026-12-13T0${hour}:00:00Z`;
  const feed = createFeedStore({
    fetchPosting: async (id) => jobRow({ id, verdict: "unknown", first_seen_at: at(5) }),
  });
  feed.add(9);
  await vi.waitFor(() => expect(feed.entries()).toHaveLength(1));

  feed.seed([
    jobRow({ id: 7, first_seen_at: at(7) }),
    jobRow({ id: 9, verdict: "fit", first_seen_at: at(5) }),
    jobRow({ id: 3, first_seen_at: at(3) }),
  ]);

  expect(feed.entries().map((entry) => entry.posting.id)).toEqual([7, 9, 3]);
  expect(feed.entries()[1]).toMatchObject({ fresh: true, posting: { verdict: "fit" } });
});
