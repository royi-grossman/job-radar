import { act, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";
import type { JobDrawer, JobRow } from "@/api/types";
import { createFakeApi, type FakeApi, type Handler, json } from "./support/fake-api";
import { AS_OF, jobDrawer, jobRow, jobsPage } from "./support/fixtures";
import { renderApp } from "./support/render";

const DRAWER = "GET /api/v1/jobs/:id";
const WATCH = "PUT /api/v1/jobs/:id/watch";

function apiWith(
  drawer: Handler = () => jobDrawer(),
  row: Partial<JobRow> = {},
  routes: Record<string, Handler> = {},
): FakeApi {
  return createFakeApi({
    "GET /api/v1/jobs": () => jobsPage([jobRow(row)]),
    [DRAWER]: drawer,
    ...routes,
  });
}

async function openDrawer(api: FakeApi, path = "/jobs?tab=all") {
  const app = renderApp({ path, api });
  await app.user.click(await screen.findByTestId("job-row"));
  const dialog = await screen.findByRole("dialog");
  return { ...app, dialog };
}

test("opening a row puts it in the URL and requests it at the list's time", async () => {
  const api = apiWith();
  const { router, dialog } = await openDrawer(api);
  expect(router.state.location.search).toMatchObject({ posting: 1 });
  await within(dialog).findByTestId("drawer-title");
  expect(api.callsTo(DRAWER)[0]?.path).toBe("/api/v1/jobs/1");
  expect(api.callsTo(DRAWER)[0]?.query.get("as_of")).toBe(AS_OF);
  expect(dialog).toHaveAccessibleName("Backend Developer");
});

test("Enter on a focused row opens the drawer", async () => {
  const { user } = renderApp({ path: "/jobs?tab=all", api: apiWith() });
  const row = await screen.findByTestId("job-row");
  act(() => row.focus());
  await user.keyboard("{Enter}");
  expect(await screen.findByRole("dialog")).toBeInTheDocument();
});

test("a linked posting waits for the list and uses its time", async () => {
  const api = apiWith();
  renderApp({ path: "/jobs?tab=all&posting=1", api });
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByTestId("drawer-title");
  for (const call of api.callsTo(DRAWER)) {
    expect(call.query.get("as_of")).toBe(AS_OF);
  }
});

test("Back closes the drawer", async () => {
  const { router } = await openDrawer(apiWith());
  act(() => router.history.back());
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(router.state.location.search).not.toHaveProperty("posting");
  expect(router.state.location.pathname).toBe("/jobs");
});

test("Escape closes the drawer", async () => {
  const { router, user } = await openDrawer(apiWith());
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(router.state.location.search).not.toHaveProperty("posting");
});

test("watching sends JSON and shows at once on the drawer and the row", async () => {
  const api = apiWith(
    () => jobDrawer(),
    { watch_reasons: ["company"] },
    {
      [WATCH]: () => new Promise(() => {}),
    },
  );
  const { user, dialog } = await openDrawer(api, "/jobs?tab=watchlist");
  const row = screen.getByTestId("job-row");
  await user.click(await within(dialog).findByRole("button", { name: "Add to watchlist" }));

  expect(await within(dialog).findByRole("button", { name: "Remove" })).toBeInTheDocument();
  await waitFor(() => expect(row).toHaveTextContent("Added by hand"));
  const [call] = api.callsTo(WATCH);
  expect(call?.path).toBe("/api/v1/jobs/1/watch");
  expect(call?.body).toEqual({ watched: true });
  expect(call?.headers.get("content-type")).toContain("application/json");
});

test("a failed watch rolls back and says so", async () => {
  const api = apiWith(
    () => jobDrawer(),
    { watch_reasons: ["company"] },
    {
      [WATCH]: () => json({ detail: "boom" }, 500),
    },
  );
  const { user, dialog } = await openDrawer(api, "/jobs?tab=watchlist");
  await user.click(await within(dialog).findByRole("button", { name: "Add to watchlist" }));
  await waitFor(() =>
    expect(document.body).toHaveTextContent(/Could not update the watchlist for .+\./),
  );
  expect(
    await within(dialog).findByRole("button", { name: "Add to watchlist" }),
  ).toBeInTheDocument();
  expect(screen.getByTestId("job-row")).not.toHaveTextContent("Added by hand");
});

test("a posting that does not exist says so", async () => {
  const api = apiWith(() => json({ detail: "not found" }, 404));
  const { dialog } = await openDrawer(api);
  expect(await within(dialog).findByText("Posting not found")).toBeInTheDocument();
});

test("evidence is highlighted in the title and body and listed", async () => {
  const title = "🚀 מפתח/ת Senior";
  const body = "😀 שלום\n\nנדרשים 5 שנים of experience";
  const offsets = (text: string, part: string) => {
    const start = Array.from(text.slice(0, text.indexOf(part))).length;
    return { start, end: start + Array.from(part).length };
  };
  const evidence: JobDrawer["evidence"] = [
    { fact: "seniority", field: "title", text: "Senior", ...offsets(title, "Senior") },
    { fact: "min_years", field: "body", text: "5 שנים", ...offsets(body, "5 שנים") },
    { fact: "role_family", field: "body", text: "somewhere", start: null, end: null },
  ];
  const api = apiWith(() => jobDrawer({ title, text: { title, body }, evidence }));
  const { dialog } = await openDrawer(api);

  const heading = await within(dialog).findByTestId("drawer-title");
  expect(heading.querySelector("mark")?.textContent).toBe("Senior");
  const text = within(dialog).getByTestId("posting-body");
  expect([...text.querySelectorAll("mark")].map((mark) => mark.textContent)).toEqual(["5 שנים"]);
  const listed = within(dialog).getAllByTestId("evidence-item");
  expect(listed).toHaveLength(3);
  expect(listed[2]).toHaveTextContent("Role family");
  expect(listed[2]).toHaveTextContent("somewhere");
});

test("the drawer shows links and each score factor", async () => {
  const api = apiWith(() =>
    jobDrawer({
      score_breakdown: {
        total: 47,
        factors: [
          { factor: "freshness", points: 7.47, reason: "seen today" },
          { factor: "moon_phase", points: 40, reason: "waxing" },
        ],
      },
    }),
  );
  const { dialog } = await openDrawer(api);
  const posting = await within(dialog).findByRole("link", { name: "Open posting" });
  const apply = within(dialog).getByRole("link", { name: "Apply" });
  expect(posting).toHaveAttribute("href", "https://jobs.example/1");
  expect(apply).toHaveAttribute("href", "https://jobs.example/1/apply");
  for (const link of [posting, apply]) {
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  }
  const factors = within(dialog).getAllByTestId("score-factor");
  expect(factors[0]).toHaveTextContent("Freshness");
  expect(factors[0]).toHaveTextContent("seen today");
  expect(factors[0]).not.toHaveTextContent("7.47");
  expect(factors[1]).toHaveTextContent("moon_phase");
  expect(factors[1]).toHaveTextContent("40");
});

test("a verdict without points is listed, other factors without points are not", async () => {
  const api = apiWith(() =>
    jobDrawer({
      score_breakdown: {
        total: 7,
        factors: [
          { factor: "verdict", points: 0, reason: "unfit" },
          { factor: "freshness", points: 7, reason: "seen today" },
          { factor: "cv_match", points: 0, reason: "" },
          { factor: "funding", points: 0, reason: "" },
        ],
      },
    }),
  );
  const { dialog } = await openDrawer(api);
  const factors = await within(dialog).findAllByTestId("score-factor");
  expect(factors).toHaveLength(2);
  expect(factors[0]).toHaveTextContent("Verdict0unfit");
  expect(factors[1]).toHaveTextContent("Freshness");
  expect(dialog).not.toHaveTextContent(/CV match|Funding|Not scored/);
});

test.each([true, false])("a posting with abroad %s is tagged only when true", async (abroad) => {
  const api = apiWith(() => jobDrawer({ abroad }), { abroad });
  const { dialog } = await openDrawer(api);
  await within(dialog).findByTestId("drawer-title");
  const chips = abroad ? 1 : 0;
  expect(within(dialog).queryAllByTestId("abroad-chip")).toHaveLength(chips);
  expect(within(screen.getByTestId("job-row")).queryAllByTestId("abroad-chip")).toHaveLength(chips);
});

test("a posting without facts is not classified yet", async () => {
  const facts = {
    facts_missing: true,
    verdict: "unknown",
    method: null,
    role_family: null,
    seniority: null,
    min_years: null,
    rules_version: null,
    classified_at: null,
  };
  const api = apiWith(() => jobDrawer(facts), facts);
  const { dialog } = await openDrawer(api);
  expect(await within(dialog).findByText("Not classified yet")).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent("Unclear");
});

test("a posting the rules decided shows its method and rules version as before", async () => {
  const { dialog } = await openDrawer(apiWith(() => jobDrawer()));
  expect(await within(dialog).findByText("Rules version")).toBeInTheDocument();
  expect(within(dialog).getByText("Rules")).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent("Prompt version");
});

test("a posting a model read names the model and the prompt version", async () => {
  const facts = { method: "llm", rules_version: "claude-haiku-5-5/llm-1" };
  const { dialog } = await openDrawer(apiWith(() => jobDrawer(facts), facts));
  expect(await within(dialog).findByText("LLM · Claude Haiku 5.5")).toBeInTheDocument();
  expect(within(dialog).getByText("Prompt version")).toBeInTheDocument();
  expect(within(dialog).getByText("llm-1")).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent("Rules version");
});

test("a posting a model read but could not decide still names the prompt version", async () => {
  const facts = { method: "none", rules_version: "claude-haiku-5-5/llm-1" };
  const { dialog } = await openDrawer(apiWith(() => jobDrawer(facts), facts));
  expect(await within(dialog).findByText("Prompt version")).toBeInTheDocument();
  expect(within(dialog).getByText("llm-1")).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent("Rules version");
});

test("a model id without a display name shows as it is", async () => {
  const facts = { method: "llm", rules_version: "acme/tiny-7b/llm-1" };
  const { dialog } = await openDrawer(apiWith(() => jobDrawer(facts), facts));
  expect(await within(dialog).findByText("LLM · acme/tiny-7b")).toBeInTheDocument();
  expect(within(dialog).getByText("llm-1")).toBeInTheDocument();
});

test("the quotes of a model's facts are listed like the rules' evidence", async () => {
  const text = { title: "Engineer", body: "Four years in the field is typical." };
  const facts = {
    method: "llm",
    rules_version: "claude-haiku-5-5/llm-1",
    text,
    evidence: [
      { fact: "min_years", field: "body", start: 0, end: 23, text: "Four years in the field" },
    ],
  };
  const { dialog } = await openDrawer(apiWith(() => jobDrawer(facts), facts));
  const items = await within(dialog).findAllByTestId("evidence-item");
  expect(items).toHaveLength(1);
  expect(items[0]).toHaveTextContent("Four years in the field");
});
