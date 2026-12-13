import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const INDEX_HTML = resolve(import.meta.dirname, "../../index.html");

/** Runs the script of `index.html` that sets the theme before React mounts. */
export function runThemeScript(): void {
  const page = new DOMParser().parseFromString(readFileSync(INDEX_HTML, "utf8"), "text/html");
  const code = page.getElementById("theme-loader")?.textContent;
  if (!code) {
    throw new Error("index.html has no theme-loader script");
  }
  new Function(code)();
}
