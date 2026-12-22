import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { renderApp } from "./support/render";

test("the data screens are grouped after the main links, and Settings comes last", async () => {
  renderApp({ path: "/pipeline" });
  const nav = await screen.findByRole("navigation", { name: "Main" });
  const links = within(nav).getAllByRole("link");
  expect(links.map((link) => link.textContent)).toEqual([
    "Dashboard",
    "Jobs",
    "Companies",
    "Applications",
    "Board check",
    "Sources",
    "Label",
    "Settings",
  ]);
  const group = within(nav).getByText("Behind the scenes");
  const { DOCUMENT_POSITION_PRECEDING, DOCUMENT_POSITION_FOLLOWING } = Node;
  expect(group.compareDocumentPosition(links[3] as HTMLElement)).toBe(DOCUMENT_POSITION_PRECEDING);
  expect(group.compareDocumentPosition(links[4] as HTMLElement)).toBe(DOCUMENT_POSITION_FOLLOWING);
  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Applications");
  expect(within(nav).getByRole("link", { name: "Applications" })).toHaveAttribute(
    "href",
    "/pipeline",
  );
});
