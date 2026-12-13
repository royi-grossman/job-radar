import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";
import { createFakeApi } from "./support/fake-api";
import { companyRow, jobDrawer, jobRow, jobsPage, labelNext } from "./support/fixtures";
import { renderApp } from "./support/render";

const TITLE = "מפתח/ת Backend";
const COMPANY = "חברה בע״מ";
const LOCATION = "תל אביב";
const FIRST = "פסקה ראשונה";
const SECOND = "Second paragraph";

const posting = {
  title: TITLE,
  company: { id: 10, name: COMPANY },
  location: LOCATION,
};
const drawer = jobDrawer({ ...posting, text: { title: TITLE, body: `${FIRST}\n\n${SECOND}` } });

/** The closest element that sets a direction must set it to automatic. */
function expectAutoDirection(container: HTMLElement, text: string): void {
  const element = within(container).getByText(text);
  expect(element.closest("[dir]")).toHaveAttribute("dir", "auto");
}

test("the page itself reads left to right", () => {
  const html = readFileSync(resolve(import.meta.dirname, "../index.html"), "utf8");
  const page = new DOMParser().parseFromString(html, "text/html");
  expect(page.documentElement.getAttribute("dir")).toBe("ltr");
  expect(page.documentElement.getAttribute("lang")).toBe("en");
});

test("job rows set automatic direction on title and company", async () => {
  const api = createFakeApi({ "GET /api/v1/jobs": () => jobsPage([jobRow(posting)]) });
  renderApp({ path: "/jobs", api });
  const row = await screen.findByTestId("job-row");
  expectAutoDirection(row, TITLE);
  expectAutoDirection(row, COMPANY);
});

test("feed items set automatic direction on title and company", async () => {
  const api = createFakeApi({ "GET /api/v1/jobs": () => jobsPage([jobRow(posting)]) });
  renderApp({ path: "/", api });
  const feedItem = await screen.findByTestId("feed-item");
  expectAutoDirection(feedItem, TITLE);
  expectAutoDirection(feedItem, COMPANY);
});

test("company rows set automatic direction on both names", async () => {
  const api = createFakeApi({
    "GET /api/v1/companies": () => ({
      items: [companyRow({ name: "Wix", name_he: COMPANY })],
      next_cursor: null,
    }),
  });
  renderApp({ path: "/companies", api });
  const row = await screen.findByTestId("company-row");
  expectAutoDirection(row, "Wix");
  expectAutoDirection(row, COMPANY);
});

test("the drawer sets automatic direction on posting text", async () => {
  const api = createFakeApi({
    "GET /api/v1/jobs": () => jobsPage([jobRow(posting)]),
    "GET /api/v1/jobs/:id": () => drawer,
  });
  renderApp({ path: "/jobs?posting=1", api });
  const dialog = await screen.findByTestId("posting-drawer");
  await within(dialog).findByText(SECOND);
  for (const text of [TITLE, COMPANY, LOCATION, FIRST, SECOND]) {
    expectAutoDirection(dialog, text);
  }
});

test("the label screen sets automatic direction on posting text", async () => {
  const api = createFakeApi({
    "GET /api/v1/labels/next": () => labelNext(drawer),
  });
  renderApp({ path: "/label", api });
  const card = await screen.findByTestId("label-posting");
  for (const text of [TITLE, COMPANY, LOCATION, FIRST, SECOND]) {
    expectAutoDirection(card, text);
  }
});
