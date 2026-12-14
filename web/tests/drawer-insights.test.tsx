import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "./support/fake-api";
import { jobDrawer } from "./support/fixtures";
import { renderApp } from "./support/render";

const INSIGHTS = "GET /api/v1/jobs/:id/insights";

test("the model's verdict and quotes show when there is one", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs/:id": () => jobDrawer({ id: 7 }),
    [INSIGHTS]: () => ({
      similar: [],
      model: {
        model: "test-model",
        verdict: "fit",
        summary: "Good match.",
        quotes: ["Build services"],
        strengths: ["Python"],
        gaps: ["Kubernetes"],
      },
    }),
  });
  renderApp({ path: "/?posting=7", api });
  const block = await screen.findByTestId("model-verdict");
  expect(block).toHaveTextContent("Model verdict");
  expect(block).toHaveTextContent("Build services");
  expect(block).toHaveTextContent("Python");
  expect(block).toHaveTextContent("Kubernetes");
  expect(screen.getByText("No similar open roles.")).toBeInTheDocument();
});

test("without a model verdict there is no block, and a similar role opens in place", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs/:id": (call) =>
      jobDrawer({
        id: Number(call.params.id),
        title: `Posting ${call.params.id}`,
        text: { title: `Posting ${call.params.id}`, body: "Text." },
      }),
    [INSIGHTS]: () => ({
      model: null,
      similar: [
        {
          id: 8,
          title: "Backend Engineer",
          company_name: "Globex",
          company_id: 11,
          has_logo: false,
          score: 91.4,
        },
      ],
    }),
  });
  const { router, user } = renderApp({ path: "/?posting=7", api });
  const dialog = await screen.findByRole("dialog");
  expect(screen.queryByTestId("model-verdict")).not.toBeInTheDocument();
  const item = await within(dialog).findByTestId("similar-item");
  expect(item).toHaveTextContent("91% match");
  await user.click(item);
  expect(await within(dialog).findByText("Posting 8")).toBeInTheDocument();
  expect(router.state.location.search).toMatchObject({ posting: 8 });
});

test("the score shows as a ring with its number and one bar per factor", async () => {
  const api = createFakeApi({ "GET /api/v1/jobs/:id": () => jobDrawer({ id: 7 }) });
  renderApp({ path: "/?posting=7", api });
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("img", { name: "Score 72" })).toBeInTheDocument();
  expect(within(dialog).getAllByTestId("score-factor")).toHaveLength(1);
});

test("the drawer lists the model verdict first and the posting text last", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs/:id": () =>
      jobDrawer({
        id: 7,
        score_breakdown: {
          total: 40,
          factors: [
            { factor: "verdict", points: 40, reason: "fit" },
            { factor: "cv_match", points: 0, reason: "" },
            { factor: "funding", points: 0, reason: "" },
          ],
        },
      }),
    [INSIGHTS]: () => ({
      similar: [],
      model: {
        model: "claude-opus-5-5",
        verdict: "fit",
        summary: "Good match.",
        quotes: [],
        strengths: [],
        gaps: [],
      },
    }),
  });
  renderApp({ path: "/?posting=7", api });
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByTestId("model-verdict");
  expect(within(dialog).getByTestId("model-verdict")).toHaveTextContent("Claude Opus 5.5");
  const headings = within(dialog)
    .getAllByRole("heading", { level: 3 })
    .map((heading) => heading.textContent);
  expect(headings).toEqual([
    "Model verdict",
    "Score",
    "Classification",
    "Evidence",
    "Similar roles",
    "Posting text",
  ]);
  expect(within(dialog).getAllByTestId("score-factor")).toHaveLength(1);
  expect(within(dialog).getByTestId("unscored-factors")).toHaveTextContent(
    "Not scored yet: CV match, Funding",
  );
});
