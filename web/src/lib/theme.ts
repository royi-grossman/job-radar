export type Theme = "dark" | "light";

export const THEME_STORAGE_KEY = "job-radar.theme";

/** The stored theme; "dark" when nothing is stored, the value is unknown or storage throws. */
export function loadTheme(storage?: Pick<Storage, "getItem">): Theme {
  try {
    const stored = (storage ?? window.localStorage).getItem(THEME_STORAGE_KEY);
    return stored === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

/** Stores the theme; a storage that throws is ignored. */
export function saveTheme(theme: Theme, storage?: Pick<Storage, "setItem">): void {
  try {
    (storage ?? window.localStorage).setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Without storage the choice lasts until the page is reloaded.
  }
}

/** Sets or removes the `dark` class on `root` (the `<html>` element by default). */
export function applyTheme(theme: Theme, root: Element = document.documentElement): void {
  root.classList.toggle("dark", theme === "dark");
}
