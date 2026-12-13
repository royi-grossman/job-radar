export type Theme = "dark" | "light";

export const THEME_STORAGE_KEY = "job-radar.theme";

/** The stored theme; "dark" when nothing is stored, the value is unknown or storage throws. */
export function loadTheme(_storage?: Pick<Storage, "getItem">): Theme {
  throw new Error("not implemented");
}

/** Stores the theme; a storage that throws is ignored. */
export function saveTheme(_theme: Theme, _storage?: Pick<Storage, "setItem">): void {
  throw new Error("not implemented");
}

/** Sets or removes the `dark` class on `root` (the `<html>` element by default). */
export function applyTheme(_theme: Theme, _root?: Element): void {
  throw new Error("not implemented");
}
