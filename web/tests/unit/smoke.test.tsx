import { waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "../support/fake-api";
import { renderApp } from "../support/render";

test("the app mounts on a route with typed search parameters", async () => {
  const { router } = renderApp({ path: "/jobs?tab=all&company=10" });

  await waitFor(() => expect(router.state.location.pathname).toBe("/jobs"));
  expect(router.state.location.search).toEqual({ tab: "all", company: 10 });
});

test("the fake API records what the typed client sends", async () => {
  const api = createFakeApi({ "PUT /api/v1/jobs/:id/watch": () => ({ watched: true }) });
  const { createApiClient } = await import("@/api/client");

  const { data } = await createApiClient({ fetch: api.fetch }).PUT("/api/v1/jobs/{id}/watch", {
    params: { path: { id: 7 } },
    body: { watched: true },
    signal: new AbortController().signal,
  });

  expect(data).toEqual({ watched: true });
  expect(api.calls[0]?.headers.get("content-type")).toBe("application/json");
  expect(api.calls[0]?.body).toEqual({ watched: true });
  expect(window.localStorage).toBeDefined();
});
