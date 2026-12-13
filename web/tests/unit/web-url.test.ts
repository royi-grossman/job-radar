import { expect, test } from "vitest";
import { isWebUrl } from "@/lib/url";

test("only http and https addresses are offered as links", () => {
  expect(isWebUrl("https://jobs.example/1")).toBe(true);
  expect(isWebUrl("http://jobs.example/1")).toBe(true);
  for (const url of ["javascript:alert(1)", "data:text/html,x", "/relative", "", null]) {
    expect(isWebUrl(url)).toBe(false);
  }
});
