import { act, renderHook, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { useCompanyWatch, useJobWatch, useSaveLabel, useSkipLabel } from "@/api/mutations";
import { createFakeApi, json, networkError } from "./support/fake-api";
import { dashboard, jobRow, jobsPage } from "./support/fixtures";
import { createHarness, renderApp, wrapperFor } from "./support/render";

test("an unreachable API shows a banner and Retry asks again", async () => {
  let down = true;
  const api = createFakeApi({
    "GET /api/v1/dashboard": () => (down ? networkError() : dashboard({ companies: 5 })),
  });
  const { user } = renderApp({ path: "/", api });
  expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the API.");
  const before = api.callsTo("GET /api/v1/dashboard").length;

  down = false;
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(api.callsTo("GET /api/v1/dashboard").length).toBeGreaterThan(before);
});

test("a server error on the jobs list shows the banner", async () => {
  let down = true;
  const api = createFakeApi({
    "GET /api/v1/jobs": () => (down ? json({ detail: "boom" }, 503) : jobsPage([jobRow()])),
  });
  const { user } = renderApp({ path: "/jobs", api });
  expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the API.");
  down = false;
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByTestId("job-row")).toBeInTheDocument();
});

test("every write sends JSON", async () => {
  const api = createFakeApi({
    "PUT /api/v1/jobs/:id/watch": () => ({ watched: true }),
    "PUT /api/v1/companies/:id/watch": () => ({ watched: false }),
    "PUT /api/v1/labels/:id": () => ({
      verdict: "fit",
      role_family: "backend",
      min_years: null,
      labelled_at: "2026-12-13T10:00:00Z",
    }),
    "POST /api/v1/labels/:id/skip": () => ({}),
  });
  const { services } = createHarness({ api });
  const { result } = renderHook(
    () => ({
      job: useJobWatch(),
      company: useCompanyWatch(),
      save: useSaveLabel(),
      skip: useSkipLabel(),
    }),
    { wrapper: wrapperFor(services) },
  );

  await act(async () => {
    await result.current.job.mutateAsync({ id: 1, watched: true, name: "Acme" });
    await result.current.company.mutateAsync({ id: 10, watched: false, name: "Acme" });
    await result.current.save.mutateAsync({
      postingId: 3,
      body: { verdict: "fit", role_family: "backend", min_years: null },
    });
    await result.current.skip.mutateAsync(4);
  });

  const writes = api.calls.filter((call) => call.method !== "GET");
  expect(writes.map((call) => `${call.method} ${call.path}`)).toEqual([
    "PUT /api/v1/jobs/1/watch",
    "PUT /api/v1/companies/10/watch",
    "PUT /api/v1/labels/3",
    "POST /api/v1/labels/4/skip",
  ]);
  for (const call of writes) {
    expect(call.headers.get("content-type")).toContain("application/json");
    expect(call.body).toBeDefined();
  }
});
