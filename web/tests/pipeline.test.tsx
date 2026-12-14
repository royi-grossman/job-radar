import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { PIPELINE_STORAGE_KEY } from "@/lib/pipeline-store";
import { createFakeApi } from "./support/fake-api";
import { pipeline, pipelineCard } from "./support/fixtures";
import { renderApp } from "./support/render";

function apiWith(cards = [pipelineCard()], quota = { used: 2, limit: 10 }) {
  return createFakeApi({ "GET /api/v1/pipeline": () => pipeline({ cards, quota }) });
}

const column = (stage: string) =>
  screen
    .getAllByTestId("pipeline-column")
    .find((item) => item.dataset.stage === stage) as HTMLElement;

test("cards sit in the column of their stage", async () => {
  const api = apiWith([
    pipelineCard({ id: "a", stage: "saved" }),
    pipelineCard({
      id: "b",
      stage: "interview",
      posting: { ...pipelineCard().posting, title: "Data Engineer" },
    }),
  ]);
  renderApp({ path: "/pipeline", api });
  await screen.findAllByTestId("pipeline-card");
  expect(within(column("saved")).getByText("Backend Developer")).toBeInTheDocument();
  expect(within(column("interview")).getByText("Data Engineer")).toBeInTheDocument();
  expect(within(column("offer")).getByText("Nothing here yet.")).toBeInTheDocument();
});

test("the menu moves a card and the move is kept for next time", async () => {
  const api = apiWith();
  const { user, unmount } = renderApp({ path: "/pipeline", api });
  await screen.findByTestId("pipeline-card");
  await user.click(screen.getByRole("button", { name: "Move Backend Developer" }));
  await user.click(await screen.findByRole("menuitem", { name: "Applied" }));
  expect(within(column("applied")).getByText("Backend Developer")).toBeInTheDocument();
  expect(JSON.parse(window.localStorage.getItem(PIPELINE_STORAGE_KEY) ?? "{}").moves).toEqual({
    "card-1": "applied",
  });
  unmount();

  renderApp({ path: "/pipeline", api });
  await screen.findByTestId("pipeline-card");
  expect(within(column("applied")).getByText("Backend Developer")).toBeInTheDocument();
});

test("a stored move to an unknown stage is ignored", async () => {
  window.localStorage.setItem(
    PIPELINE_STORAGE_KEY,
    JSON.stringify({ moves: { "card-1": "archive" }, day: "2000-01-01", sent: ["card-1"] }),
  );
  renderApp({ path: "/pipeline", api: apiWith() });
  await screen.findByTestId("pipeline-card");
  expect(within(column("saved")).getByText("Backend Developer")).toBeInTheDocument();
  expect(screen.getByTestId("quota-text")).toHaveTextContent("2 of 10");
});

test("the panel shows contact and draft, Copy copies it and Mark as sent lowers the quota", async () => {
  const api = apiWith([pipelineCard({ draft: "Hello there" })]);
  const { user } = renderApp({ path: "/pipeline", api });
  await user.click(await screen.findByRole("button", { name: /Backend Developer, Acme/ }));
  const panel = await screen.findByTestId("pipeline-panel");
  expect(within(panel).getByText(/Dana Test/)).toBeInTheDocument();
  expect(within(panel).getByTestId("pipeline-draft")).toHaveTextContent("Hello there");

  await user.click(within(panel).getByRole("button", { name: "Copy" }));
  expect(await navigator.clipboard.readText()).toBe("Hello there");

  expect(screen.getByTestId("quota-text")).toHaveTextContent("2 of 10");
  await user.click(within(panel).getByRole("button", { name: "Mark as sent" }));
  expect(screen.getByTestId("quota-text")).toHaveTextContent("3 of 10");
  expect(within(panel).getByRole("button", { name: "Sent" })).toBeDisabled();
  await user.click(within(panel).getByRole("button", { name: "Close" }));
  expect(within(column("contacted")).getByText("Backend Developer")).toBeInTheDocument();
});

test("a posting link is offered only for http and https", async () => {
  const card = pipelineCard();
  const api = apiWith([{ ...card, posting: { ...card.posting, url: "javascript:alert(1)" } }]);
  const { user } = renderApp({ path: "/pipeline", api });
  await user.click(await screen.findByRole("button", { name: /^Backend Developer, Acme/ }));
  await screen.findByTestId("pipeline-panel");
  expect(screen.queryByRole("link", { name: /Open posting/ })).not.toBeInTheDocument();
});
