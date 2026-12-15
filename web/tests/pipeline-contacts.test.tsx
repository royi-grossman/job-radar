import { screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";
import type { PipelineCard } from "@/api/types";
import { createFakeApi } from "./support/fake-api";
import { pipeline, pipelineCard } from "./support/fixtures";
import { renderApp } from "./support/render";

const MASKED = "D••• T•••";
const TOOLTIP = "Name hidden for privacy";

const LABELS = {
  saved: "Reach out to",
  contacted: "Reached out to",
  applied: "Your contact",
  interview: "Your contact",
  offer: "Your contact",
} as const;

const withContact = (overrides: Partial<PipelineCard> = {}) =>
  pipelineCard({ contact: { role: "Engineering manager", name: MASKED }, ...overrides });

function apiWith(cards: PipelineCard[]) {
  return createFakeApi({ "GET /api/v1/pipeline": () => pipeline({ cards }) });
}

const column = (stage: string) =>
  screen
    .getAllByTestId("pipeline-column")
    .find((item) => item.dataset.stage === stage) as HTMLElement;

test.each(Object.entries(LABELS))("a card in %s says %s", async (stage, label) => {
  renderApp({ path: "/pipeline", api: apiWith([withContact({ stage: stage as never })]) });
  await screen.findByTestId("pipeline-card");
  const card = within(column(stage)).getByTestId("pipeline-card");
  expect(within(card).getByText(label)).toBeInTheDocument();
  for (const other of new Set(Object.values(LABELS))) {
    if (other !== label) {
      expect(within(card).queryByText(other)).not.toBeInTheDocument();
    }
  }
});

test("the role comes first and the masked name second, with the privacy tooltip", async () => {
  const { user } = renderApp({ path: "/pipeline", api: apiWith([withContact()]) });
  const card = await screen.findByTestId("pipeline-card");
  const role = within(card).getByText("Engineering manager");
  const name = within(card).getByText(MASKED);
  expect(role.compareDocumentPosition(name) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const label = within(card).getByText("Reach out to");
  expect(label.compareDocumentPosition(role) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

  if (!card.querySelector(`[title="${TOOLTIP}"]`)) {
    await user.hover(name);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(TOOLTIP);
  }
});

test("the label changes when a card moves to another column", async () => {
  const { user } = renderApp({ path: "/pipeline", api: apiWith([withContact()]) });
  await screen.findByTestId("pipeline-card");
  expect(within(column("saved")).getByText("Reach out to")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Move Backend Developer" }));
  await user.click(await screen.findByRole("menuitem", { name: "Contacted" }));
  expect(within(column("contacted")).getByText("Reached out to")).toBeInTheDocument();
  expect(screen.queryByText("Reach out to")).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Move Backend Developer" }));
  await user.click(await screen.findByRole("menuitem", { name: "Interview" }));
  expect(within(column("interview")).getByText("Your contact")).toBeInTheDocument();
  expect(screen.queryByText("Reached out to")).not.toBeInTheDocument();
});

test("the card's accessible name says the contact is a role with a hidden name", async () => {
  renderApp({ path: "/pipeline", api: apiWith([withContact()]) });
  const button = await screen.findByRole("button", {
    name: /Backend Developer, Acme.*contact: Engineering manager, name hidden/,
  });
  expect(button).toBeInTheDocument();
});

test("the drawer heading uses the same label and shows the role before the masked name", async () => {
  const { user } = renderApp({
    path: "/pipeline",
    api: apiWith([withContact({ stage: "contacted" })]),
  });
  await user.click(await screen.findByRole("button", { name: /^Backend Developer, Acme/ }));
  const panel = await screen.findByTestId("pipeline-panel");
  await waitFor(() =>
    expect(within(panel).getByRole("heading", { name: "Reached out to" })).toBeInTheDocument(),
  );
  expect(within(panel).queryByRole("heading", { name: "Contact" })).not.toBeInTheDocument();
  const role = within(panel).getByText("Engineering manager");
  const name = within(panel).getByText(MASKED);
  expect(role.compareDocumentPosition(name) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("the drawer label follows a move too", async () => {
  const { user } = renderApp({ path: "/pipeline", api: apiWith([withContact()]) });
  await user.click(await screen.findByRole("button", { name: /^Backend Developer, Acme/ }));
  const panel = await screen.findByTestId("pipeline-panel");
  expect(within(panel).getByRole("heading", { name: "Reach out to" })).toBeInTheDocument();
});
