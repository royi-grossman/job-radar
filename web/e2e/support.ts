import { test as base, expect, type Locator, type Page } from "@playwright/test";

/** What went wrong in the browser while a test ran. */
export interface Problems {
  /** Console errors and uncaught exceptions. */
  console: string[];
  /** Answers of the API with a status of 400 or more. */
  responses: string[];
}

export const test = base.extend<{ problems: Problems }>({
  problems: async ({ page }, use) => {
    const problems: Problems = { console: [], responses: [] };
    page.on("console", (message) => {
      if (message.type() === "error") {
        problems.console.push(message.text());
      }
    });
    page.on("pageerror", (error) => problems.console.push(error.message));
    page.on("response", (response) => {
      if (response.url().includes("/api/") && response.status() >= 400) {
        problems.responses.push(`${response.status()} ${response.url()}`);
      }
    });
    await use(problems);
  },
});

export { expect };

/** The rows of a table, without its header row. */
export function bodyRows(table: Locator): Locator {
  return table.getByRole("row").filter({ has: table.page().getByRole("cell") });
}

export function jobsTable(page: Page): Locator {
  return page.getByRole("table", { name: "Jobs" });
}

/** Titles of the invented postings (see tests/e2e/seed.py). */
export const TITLES = {
  junior: "Junior Backend Engineer",
  fullStack: "Full Stack Developer",
  senior: "Senior Backend Engineer",
  cvMatch: "Frontend Developer",
  devops: "DevOps Engineer",
  qa: "QA Engineer",
  hebrew: "מפתחת בקאנד זוטרה",
  unclear: "Software Engineer",
  closed: "Backend Engineer (closed)",
  abroad: "Platform Engineer",
  watchedCompany: "Backend Developer, Payments",
} as const;
