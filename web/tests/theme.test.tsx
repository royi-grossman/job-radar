import { screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { applyTheme, loadTheme, saveTheme, THEME_STORAGE_KEY } from "@/lib/theme";
import { renderApp } from "./support/render";
import { runThemeScript } from "./support/theme-script";

const isDark = () => document.documentElement.classList.contains("dark");

function breakStorage(): void {
  const fail = () => {
    throw new Error("storage is blocked");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(fail);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(fail);
}

test("with nothing stored the first paint is dark", () => {
  runThemeScript();
  expect(isDark()).toBe(true);
});

test("a stored light theme is applied before the app mounts", () => {
  window.localStorage.setItem("job-radar.theme", "light");
  runThemeScript();
  expect(isDark()).toBe(false);
});

test("blocked storage leaves dark without an error", () => {
  breakStorage();
  expect(() => runThemeScript()).not.toThrow();
  expect(isDark()).toBe(true);
  expect(loadTheme()).toBe("dark");
  expect(() => saveTheme("light")).not.toThrow();
});

test("the stored value is read, written and applied", () => {
  expect(THEME_STORAGE_KEY).toBe("job-radar.theme");
  expect(loadTheme()).toBe("dark");
  saveTheme("light");
  expect(loadTheme()).toBe("light");
  applyTheme("dark");
  expect(isDark()).toBe(true);
  applyTheme("light");
  expect(isDark()).toBe(false);
});

test("Settings switches between dark and light", async () => {
  runThemeScript();
  const { user } = renderApp({ path: "/settings" });
  const dark = await screen.findByRole("radio", { name: "Dark" });
  expect(dark).toBeChecked();
  expect(isDark()).toBe(true);

  await user.click(screen.getByRole("radio", { name: "Light" }));
  await waitFor(() => expect(isDark()).toBe(false));
  expect(window.localStorage.getItem("job-radar.theme")).toBe("light");

  await user.click(dark);
  await waitFor(() => expect(isDark()).toBe(true));
  expect(window.localStorage.getItem("job-radar.theme")).toBe("dark");
});
