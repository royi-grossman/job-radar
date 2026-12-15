import { screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "./support/fake-api";
import { renderApp } from "./support/render";

const PUT = "PUT /api/v1/profile";
const ORDER = "Maximum years must not be below minimum years.";

function profileApi(stored: { min_years: number; max_years: number | null }) {
  const profile = {
    target_families: ["backend"],
    seniority: ["senior"],
    ...stored,
    is_default: false,
  };
  return createFakeApi({
    "GET /api/v1/profile": () => profile,
    [PUT]: (call) => ({ ...(call.body as object), is_default: false }),
  });
}

async function open(stored = { min_years: 3, max_years: null as number | null }) {
  const api = profileApi(stored);
  const view = renderApp({ path: "/settings", api });
  await screen.findByRole("checkbox", { name: "Senior" });
  const minimum = screen.getByLabelText("Minimum years") as HTMLInputElement;
  const maximum = screen.getByLabelText("Maximum years") as HTMLInputElement;
  return { ...view, api, minimum, maximum };
}

const save = () => screen.getByRole("button", { name: "Save" });

/** The text a box points to with aria-describedby. */
function described(input: HTMLElement): string {
  const ids = (input.getAttribute("aria-describedby") ?? "").split(/\s+/).filter(Boolean);
  return ids
    .map((id) => document.getElementById(id)?.textContent ?? "")
    .join(" ")
    .trim();
}

test("the years boxes take digits only and open the numeric keyboard", async () => {
  const { user, minimum, maximum } = await open();
  expect(minimum).toHaveAttribute("inputmode", "numeric");
  expect(maximum).toHaveAttribute("inputmode", "numeric");
  await user.clear(minimum);
  await user.type(minimum, "1a2");
  expect(minimum).toHaveValue("12");
  await user.clear(maximum);
  await user.type(maximum, "-3.5");
  expect(maximum).toHaveValue("35");
});

test("empty boxes show what they mean", async () => {
  const { user, minimum, maximum } = await open();
  await user.clear(minimum);
  expect(minimum).toHaveAttribute("placeholder", "0");
  expect(maximum).toHaveAttribute("placeholder", "No limit");
});

test("an empty minimum is saved as 0 and an empty maximum as no limit", async () => {
  const { user, api, minimum, maximum } = await open({ min_years: 3, max_years: 5 });
  await user.clear(minimum);
  await user.clear(maximum);
  expect(save()).toBeEnabled();
  await user.click(save());
  await waitFor(() => expect(api.callsTo(PUT)).toHaveLength(1));
  expect(api.callsTo(PUT)[0]?.body).toMatchObject({ min_years: 0, max_years: null });
});

test.each(["minimum", "maximum"] as const)(
  "a %s above 100 shows a message under its box and disables Save",
  async (which) => {
    const view = await open();
    const box = view[which];
    expect(described(box)).toBe("");
    await view.user.clear(box);
    await view.user.type(box, "101");
    await waitFor(() => expect(save()).toBeDisabled());
    expect(box.getAttribute("aria-describedby")).toBeTruthy();
    expect(described(box).length).toBeGreaterThan(0);
    expect(described(box)).not.toBe(ORDER);
    expect(view.api.callsTo(PUT)).toHaveLength(0);
  },
);

test("the message is announced and goes away when the value is fixed", async () => {
  const { user, minimum } = await open();
  await user.clear(minimum);
  await user.type(minimum, "101");
  const id = (minimum.getAttribute("aria-describedby") ?? "").split(/\s+/)[0] ?? "";
  const message = document.getElementById(id) as HTMLElement;
  const live = message.closest("[aria-live], [role='alert'], [role='status']");
  expect(live).not.toBeNull();
  await user.clear(minimum);
  await user.type(minimum, "10");
  await waitFor(() => expect(described(minimum)).toBe(""));
  expect(save()).toBeEnabled();
});

test("raising the minimum above the maximum shows the order message before saving", async () => {
  const { user, api, minimum, maximum } = await open({ min_years: 3, max_years: 5 });
  await user.clear(minimum);
  await user.type(minimum, "9");
  expect(await screen.findByText(ORDER)).toBeInTheDocument();
  expect(save()).toBeDisabled();
  expect(api.callsTo(PUT)).toHaveLength(0);
  await user.clear(maximum);
  await waitFor(() => expect(screen.queryByText(ORDER)).not.toBeInTheDocument());
  expect(save()).toBeEnabled();
});
