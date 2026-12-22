import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { createFakeApi, json } from "./support/fake-api";
import { reviewBoard } from "./support/fixtures";
import { renderApp } from "./support/render";

const LIST = "GET /api/v1/review/boards";
const DECIDE = "PUT /api/v1/review/boards/:id";

function apiWith(decide?: () => unknown) {
  const decided = new Set<number>();
  const items = () =>
    [
      reviewBoard({ id: 1, company_name: "Acme", token: "acme" }),
      reviewBoard({ id: 2, company_name: "Globex", token: "globex" }),
    ].filter((board) => !decided.has(board.id));
  return createFakeApi({
    [LIST]: () => ({ items: items(), total: items().length }),
    [DECIDE]: (call) => {
      const answer = decide?.();
      if (answer !== undefined) {
        return answer;
      }
      decided.add(Number(call.params.id));
      return { id: Number(call.params.id), status: "approve" };
    },
  });
}

test("the board and its company are shown side by side with the queue count", async () => {
  renderApp({ path: "/review", api: apiWith() });
  expect(await screen.findByTestId("review-company")).toHaveTextContent("Acme");
  expect(screen.getByText("acme")).toBeInTheDocument();
  expect(screen.getByTestId("review-count")).toHaveTextContent("2 waiting");
  expect(screen.getByTestId("review-nav-count")).toHaveTextContent("2");
  expect(screen.getByText("1 of 2")).toBeInTheDocument();
});

test.each([
  [93, "93"],
  [92.6, "93"],
  [100, "100"],
])("a match score of %d shows as %s", async (match_score, shown) => {
  const api = createFakeApi({
    [LIST]: () => ({ items: [reviewBoard({ match_score })], total: 1 }),
  });
  renderApp({ path: "/review", api });
  const ring = await screen.findByRole("img", { name: `Name match ${shown}` });
  expect(ring.parentElement).toHaveTextContent(new RegExp(`^${shown}$`));
});

test("the question names the company, isolated from the sentence around it", async () => {
  const name = "חברה בע״מ (2020)";
  const api = createFakeApi({
    [LIST]: () => ({ items: [reviewBoard({ company_name: name })], total: 1 }),
  });
  renderApp({ path: "/review", api });
  const question = await screen.findByTestId("review-question");
  expect(question).toHaveTextContent(`Does this job board belong to ${name}?`);
  expect(within(question).getByText(name).tagName).toBe("BDI");
});

test("A approves and R rejects, then the next board shows", async () => {
  const api = apiWith();
  const { user } = renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  await user.keyboard("a");
  await waitFor(() => expect(screen.getByTestId("review-company")).toHaveTextContent("Globex"));
  expect(api.callsTo(DECIDE)[0]?.body).toEqual({ decision: "approve" });
  expect(api.callsTo(DECIDE)[0]?.params.id).toBe("1");
  await user.keyboard("r");
  expect(await screen.findByText(/Nothing to check/)).toBeInTheDocument();
  expect(api.callsTo(DECIDE)[1]?.body).toEqual({ decision: "reject" });
});

test("the arrow keys move through the queue without deciding", async () => {
  const api = apiWith();
  const { user } = renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  await user.keyboard("{ArrowRight}");
  expect(screen.getByTestId("review-company")).toHaveTextContent("Globex");
  await user.keyboard("{ArrowLeft}");
  expect(screen.getByTestId("review-company")).toHaveTextContent("Acme");
  expect(api.callsTo(DECIDE)).toHaveLength(0);
});

test("the keys do nothing while typing in a field", async () => {
  const api = apiWith();
  const { user } = renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  const field = document.createElement("input");
  document.body.append(field);
  field.focus();
  await user.keyboard("ar");
  field.remove();
  expect(api.callsTo(DECIDE)).toHaveLength(0);
});

test("holding a key decides once", async () => {
  const api = apiWith();
  const { user } = renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  await user.keyboard("{a>3/}");
  await waitFor(() => expect(screen.getByTestId("review-company")).toHaveTextContent("Globex"));
  expect(api.callsTo(DECIDE)).toHaveLength(1);
});

test("a repeated key event decides nothing", async () => {
  const api = apiWith();
  renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  fireEvent.keyDown(window, { key: "a", code: "KeyA", repeat: true });
  fireEvent.keyDown(window, { key: "a", code: "KeyA", ctrlKey: true });
  fireEvent.keyDown(window, { key: "r", code: "KeyR", metaKey: true });
  expect(api.callsTo(DECIDE)).toHaveLength(0);
});

test("a fast double press sends one decision", async () => {
  const api = apiWith();
  renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  fireEvent.keyDown(window, { key: "a", code: "KeyA" });
  fireEvent.keyDown(window, { key: "r", code: "KeyR" });
  await waitFor(() => expect(screen.getByTestId("review-company")).toHaveTextContent("Globex"));
  expect(api.callsTo(DECIDE)).toHaveLength(1);
  expect(api.callsTo(DECIDE)[0]?.body).toEqual({ decision: "approve" });
});

test("a failed decision puts the board back by itself, before any refetch", async () => {
  let lists = 0;
  const api = apiWith(() => json({ detail: "gone" }, 409));
  api.on(LIST, () => {
    lists += 1;
    if (lists > 1) {
      // The refetch after the failure never answers, so only the rollback can restore the board.
      return new Promise<never>(() => undefined);
    }
    return {
      items: [
        reviewBoard({ id: 1, company_name: "Acme", token: "acme" }),
        reviewBoard({ id: 2, company_name: "Globex", token: "globex" }),
      ],
      total: 2,
    };
  });
  const { user } = renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  await user.click(screen.getByRole("button", { name: "Approve" }));
  await waitFor(() => expect(api.callsTo(DECIDE)).toHaveLength(1));
  await waitFor(() => expect(lists).toBeGreaterThan(1));
  expect(screen.getByTestId("review-company")).toHaveTextContent("Acme");
  expect(screen.getByTestId("review-count")).toHaveTextContent("2 waiting");
});

test("a decision refreshes the pages that count boards", async () => {
  const { user, services, api } = renderApp({ path: "/review", api: apiWith() });
  await screen.findByTestId("review-company");
  const spy = vi.spyOn(services.queryClient, "invalidateQueries");
  await user.click(screen.getByRole("button", { name: "Approve" }));
  await waitFor(() => expect(api.callsTo(DECIDE)).toHaveLength(1));
  await waitFor(() => expect(spy.mock.calls.length).toBeGreaterThanOrEqual(7));
  const keys = spy.mock.calls.map(([filters]) => filters?.queryKey);
  for (const key of [
    ["review-boards"],
    ["companies"],
    ["company"],
    ["companies-summary"],
    ["dashboard"],
    ["dashboard-charts"],
    ["sources"],
  ]) {
    expect(keys).toContainEqual(key);
  }
});

test("a board link is offered only for http and https", async () => {
  const api = createFakeApi({
    [LIST]: () => ({ items: [reviewBoard({ board_url: "javascript:alert(1)" })], total: 1 }),
  });
  renderApp({ path: "/review", api });
  await screen.findByTestId("review-company");
  expect(screen.queryByRole("link", { name: /Open board/ })).not.toBeInTheDocument();
});

test("an empty queue says so and the navigation has no count", async () => {
  renderApp({ path: "/review" });
  expect(await screen.findByText(/Nothing to check/)).toBeInTheDocument();
  expect(screen.queryByTestId("review-nav-count")).not.toBeInTheDocument();
});

test("the rest of the queue is listed and a click picks the board", async () => {
  const { user } = renderApp({ path: "/review", api: apiWith() });
  await screen.findByTestId("review-company");
  const items = screen.getAllByTestId("review-queue-item");
  expect(items).toHaveLength(2);
  expect(items[0]).toHaveAttribute("aria-current", "true");
  await user.click(items[1] as HTMLElement);
  expect(screen.getByTestId("review-company")).toHaveTextContent("Globex");
  expect(screen.getAllByTestId("review-queue-item")[1]).toHaveAttribute("aria-current", "true");
  expect(screen.getByText("2 of 2")).toBeInTheDocument();
});
