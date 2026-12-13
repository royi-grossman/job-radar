import { screen, waitFor } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { expect, test } from "vitest";
import { createFakeApi, type FakeApi, json, noContent } from "./support/fake-api";
import { labelNext, labelProgress } from "./support/fixtures";
import { renderApp } from "./support/render";

const NEXT = "GET /api/v1/labels/next";
const SAVE = "PUT /api/v1/labels/:id";
const SKIP = "POST /api/v1/labels/:id/skip";

/** A queue of two postings that moves on after each save or skip. */
function queueApi(): FakeApi {
  const queue = [
    { id: 1, title: "First posting" },
    { id: 2, title: "Second posting" },
  ];
  let position = 0;
  const api = createFakeApi({
    [NEXT]: () => {
      const posting = queue[position];
      return posting === undefined ? noContent() : labelNext(posting);
    },
    [SAVE]: (call) => {
      if (queue[position]?.id === Number(call.params.id)) {
        position += 1;
      }
      return { ...(call.body as object), labelled_at: "2026-12-13T10:00:00Z" };
    },
    [SKIP]: () => {
      position += 1;
      return {};
    },
  });
  return api;
}

async function openLabel(api: FakeApi = queueApi()) {
  const app = renderApp({ path: "/label", api });
  await screen.findByTestId("label-posting");
  return { ...app, api };
}

const radio = (name: string) => screen.getByRole("radio", { name });
const family = () => screen.getByRole("combobox", { name: "Role family" });
const years = () => screen.getByRole("textbox", { name: "Minimum years" });
const button = (name: string) => screen.getByRole("button", { name });

async function fill(user: UserEvent, verdict: string, role: string, minYears = "") {
  await user.click(radio(verdict));
  await user.selectOptions(family(), role);
  if (minYears !== "") {
    await user.type(years(), minYears);
  }
}

test("nothing about the classifier's answer is shown or prefilled", async () => {
  const api = createFakeApi({
    [NEXT]: () =>
      labelNext({
        title: "Some title",
        department: "Platform",
        verdict: "unfit",
        role_family: "embedded",
        min_years: 9,
        seniority: "senior",
        score: 87,
        text: { title: "Some title", body: "Plain description." },
        evidence: [{ fact: "role_family", field: "body", text: "Plain", start: 0, end: 5 }],
        score_breakdown: {
          total: 87,
          factors: [{ factor: "verdict", points: 87, reason: "hidden-reason" }],
        },
      }),
  });
  await openLabel(api);
  const card = screen.getByTestId("label-posting");
  for (const shown of ["Some title", "Acme", "Tel Aviv", "Platform", "Plain description."]) {
    expect(card).toHaveTextContent(shown);
  }
  expect(screen.getByRole("link", { name: "Open original posting" })).toHaveAttribute(
    "href",
    "https://jobs.example/1",
  );
  expect(screen.queryByTestId("verdict-chip")).toBeNull();
  expect(screen.queryByTestId("score-factor")).toBeNull();
  expect(document.querySelector("mark")).toBeNull();
  for (const hidden of ["87", "hidden-reason", "Embedded", "Senior", "9", "Not a fit"]) {
    expect(card).not.toHaveTextContent(hidden);
  }
  for (const name of ["Fit", "Not a fit", "Unclear"]) {
    expect(radio(name)).not.toBeChecked();
  }
  expect(family()).toHaveValue("");
  expect(years()).toHaveValue("");
});

test("progress is shown against both targets", async () => {
  const api = createFakeApi({
    [NEXT]: () => labelNext({}, { labelled: 12, labelled_hebrew: 4 }),
    "GET /api/v1/labels/progress": () => labelProgress({ labelled: 12, labelled_hebrew: 4 }),
  });
  await openLabel(api);
  expect(screen.getByRole("progressbar", { name: "Labelled" })).toHaveAttribute(
    "aria-valuenow",
    "12",
  );
  expect(screen.getByRole("progressbar", { name: "Hebrew" })).toHaveAttribute("aria-valuenow", "4");
  expect(document.body).toHaveTextContent("12 / 60");
  expect(document.body).toHaveTextContent("4 / 25");
});

test("saving needs a verdict and a role family, then moves on", async () => {
  const { api, user } = await openLabel();
  expect(button("Save")).toBeDisabled();
  await user.click(radio("Unclear"));
  expect(button("Save")).toBeDisabled();
  await user.selectOptions(family(), "backend");
  expect(button("Save")).toBeEnabled();
  await user.type(years(), "3");
  await user.click(button("Save"));

  await screen.findByText("Second posting");
  const [call] = api.callsTo(SAVE);
  expect(call?.path).toBe("/api/v1/labels/1");
  expect(call?.body).toEqual({ verdict: "unclear", role_family: "backend", min_years: 3 });
  expect(call?.headers.get("content-type")).toContain("application/json");
  expect(family()).toHaveValue("");
  expect(years()).toHaveValue("");
  expect(radio("Unclear")).not.toBeChecked();
});

test("an empty years field is sent as null and zero as zero", async () => {
  const { api, user } = await openLabel();
  await fill(user, "Fit", "unknown");
  await user.click(button("Save"));
  await screen.findByText("Second posting");
  await fill(user, "Not a fit", "qa", "0");
  await user.click(button("Save"));
  await waitFor(() => expect(api.callsTo(SAVE)).toHaveLength(2));
  expect(api.callsTo(SAVE).map((call) => call.body)).toEqual([
    { verdict: "fit", role_family: "unknown", min_years: null },
    { verdict: "unfit", role_family: "qa", min_years: 0 },
  ]);
});

test("years that are not a whole number block saving", async () => {
  const { api, user } = await openLabel();
  await fill(user, "Fit", "backend", "2.5");
  expect(screen.getByText("Enter a whole number, 0 or more.")).toBeInTheDocument();
  expect(button("Save")).toBeDisabled();
  await user.clear(years());
  await user.type(years(), "-1");
  expect(button("Save")).toBeDisabled();
  expect(api.callsTo(SAVE)).toHaveLength(0);
});

test("skip posts an empty JSON object and moves on", async () => {
  const { api, user } = await openLabel();
  await user.click(button("Skip"));
  await screen.findByText("Second posting");
  const [call] = api.callsTo(SKIP);
  expect(call?.path).toBe("/api/v1/labels/1/skip");
  expect(call?.body).toEqual({});
  expect(call?.headers.get("content-type")).toContain("application/json");
});

test("an empty queue says it is done, with the counts", async () => {
  const api = createFakeApi({
    "GET /api/v1/labels/progress": () => labelProgress({ labelled: 61, labelled_hebrew: 26 }),
  });
  renderApp({ path: "/label", api });
  expect(await screen.findByRole("heading", { name: "Queue done" })).toBeInTheDocument();
  await waitFor(() => expect(document.body).toHaveTextContent("61 labelled, 26 in Hebrew."));
});

test("a rejected save shows the API's message", async () => {
  const api = queueApi();
  api.on(SAVE, () =>
    json(
      {
        detail: [{ loc: ["body", "min_years"], msg: "Years look wrong", type: "value_error" }],
      },
      422,
    ),
  );
  const { user } = await openLabel(api);
  await fill(user, "Fit", "backend");
  await user.click(button("Save"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Years look wrong");
  expect(screen.getByText("First posting")).toBeInTheDocument();
});

test("number keys choose the verdict and S skips", async () => {
  const { api, user } = await openLabel();
  await user.keyboard("1");
  expect(radio("Fit")).toBeChecked();
  await user.keyboard("2");
  expect(radio("Not a fit")).toBeChecked();
  await user.keyboard("3");
  expect(radio("Unclear")).toBeChecked();
  await user.keyboard("s");
  await screen.findByText("Second posting");
  expect(api.callsTo(SKIP)).toHaveLength(1);
});

test("Ctrl+Enter saves a complete form", async () => {
  const { api, user } = await openLabel();
  await user.selectOptions(family(), "data");
  await user.click(radio("Fit"));
  await user.keyboard("{Control>}{Enter}{/Control}");
  await screen.findByText("Second posting");
  expect(api.callsTo(SAVE)[0]?.body).toEqual({
    verdict: "fit",
    role_family: "data",
    min_years: null,
  });
});

test("keys typed in the years field are not shortcuts", async () => {
  const { api, user } = await openLabel();
  await user.type(years(), "12s3");
  expect(years()).toHaveValue("12s3");
  for (const name of ["Fit", "Not a fit", "Unclear"]) {
    expect(radio(name)).not.toBeChecked();
  }
  expect(api.callsTo(SKIP)).toHaveLength(0);
});

test("Previous reopens the last saved posting with its label", async () => {
  const { api, user } = await openLabel();
  expect(button("Previous")).toBeDisabled();
  await fill(user, "Not a fit", "frontend", "4");
  await user.click(button("Save"));
  await screen.findByText("Second posting");

  await user.click(button("Previous"));
  await screen.findByText("First posting");
  expect(radio("Not a fit")).toBeChecked();
  expect(family()).toHaveValue("frontend");
  expect(years()).toHaveValue("4");

  await user.click(radio("Fit"));
  await user.click(button("Save"));
  await screen.findByText("Second posting");
  const saves = api.callsTo(SAVE);
  expect(saves.map((call) => call.path)).toEqual(["/api/v1/labels/1", "/api/v1/labels/1"]);
  expect(saves[1]?.body).toEqual({ verdict: "fit", role_family: "frontend", min_years: 4 });
});

test("reaching both targets is noted and labelling goes on", async () => {
  let saved = false;
  const progress = () => ({ labelled: saved ? 60 : 59, labelled_hebrew: 25 });
  const api = createFakeApi({
    [NEXT]: () =>
      labelNext(
        saved ? { id: 2, title: "Second posting" } : { id: 1, title: "First posting" },
        progress(),
      ),
    "GET /api/v1/labels/progress": () => labelProgress(progress()),
    [SAVE]: (call) => {
      saved = true;
      return { ...(call.body as object), labelled_at: "2026-12-13T10:00:00Z" };
    },
  });
  const { user } = await openLabel(api);
  expect(screen.queryByText("Target met. You can keep labelling.")).toBeNull();
  await fill(user, "Fit", "backend");
  await user.click(button("Save"));
  expect(await screen.findByText("Target met. You can keep labelling.")).toBeInTheDocument();
  expect(await screen.findByText("Second posting")).toBeInTheDocument();
});
