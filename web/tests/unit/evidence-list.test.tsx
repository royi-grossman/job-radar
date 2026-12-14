import { screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { createFakeApi } from "../support/fake-api";
import { jobDrawer } from "../support/fixtures";
import { renderApp } from "../support/render";

test("repeated evidence is listed without a console warning", async () => {
  const error = vi.spyOn(console, "error");
  const item = { fact: "min_years", field: "body", text: "3 years", start: null, end: null };
  const api = createFakeApi({
    "GET /api/v1/jobs/:id": () => jobDrawer({ evidence: [item, item] }),
  });

  // The drawer links to the company page, so it needs the router.
  renderApp({ path: "/?posting=1", api });

  expect(await screen.findAllByTestId("evidence-item")).toHaveLength(2);
  expect(error).not.toHaveBeenCalled();
});
