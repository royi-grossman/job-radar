import { screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "./support/fake-api";
import { renderApp } from "./support/render";

const PUT = "PUT /api/v1/profile";
const DELETE = "DELETE /api/v1/profile";

function profileApi() {
  const stored = {
    target_families: ["backend"],
    seniority: ["senior"],
    min_years: 3,
    max_years: null,
    is_default: false,
  };
  return createFakeApi({
    "GET /api/v1/profile": () => stored,
    [PUT]: (call) => ({ ...(call.body as object), is_default: false }),
    [DELETE]: () => ({ ...stored, seniority: ["entry"], is_default: true }),
  });
}

test("the profile form shows the stored profile and saves what was changed", async () => {
  const api = profileApi();
  const { user } = renderApp({ path: "/settings", api });
  expect(await screen.findByRole("checkbox", { name: "Senior" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Backend" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Frontend" })).not.toBeChecked();
  expect(screen.getByRole("spinbutton", { name: "Maximum years" })).toHaveValue(null);

  await user.click(screen.getByRole("checkbox", { name: "Mid" }));
  await user.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() => expect(api.callsTo(PUT)).toHaveLength(1));
  expect(api.callsTo(PUT)[0]?.body).toEqual({
    target_families: ["backend"],
    seniority: ["mid", "senior"],
    min_years: 3,
    max_years: null,
  });
});

test("saving needs a role family and a sensible year range", async () => {
  const api = profileApi();
  const { user } = renderApp({ path: "/settings", api });
  await user.click(await screen.findByRole("checkbox", { name: "Backend" }));
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  await user.click(screen.getByRole("checkbox", { name: "Backend" }));
  await user.type(screen.getByRole("spinbutton", { name: "Maximum years" }), "1");
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(api.callsTo(PUT)).toHaveLength(0);
});

test("Reset to default asks the API to forget the profile", async () => {
  const api = profileApi();
  const { user } = renderApp({ path: "/settings", api });
  await user.click(await screen.findByRole("button", { name: "Reset to default" }));
  await waitFor(() => expect(api.callsTo(DELETE)).toHaveLength(1));
  expect(api.callsTo(DELETE)[0]?.headers.get("content-type")).toContain("application/json");
});
