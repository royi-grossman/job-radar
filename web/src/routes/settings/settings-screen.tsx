import { useState } from "react";
import { applyTheme, loadTheme, saveTheme, type Theme } from "../../lib/theme";
import { t } from "../../strings/t";

const THEMES = [
  ["dark", "settings.dark"],
  ["light", "settings.light"],
] as const;

export function SettingsScreen() {
  const [theme, setTheme] = useState(loadTheme);
  const choose = (next: Theme) => {
    setTheme(next);
    saveTheme(next);
    applyTheme(next);
  };
  return (
    <>
      <h1 className="text-2xl font-semibold">{t("settings.title")}</h1>
      <div role="radiogroup" aria-label={t("settings.theme")} className="flex items-center gap-4">
        <span aria-hidden="true">{t("settings.theme")}</span>
        {THEMES.map(([value, key]) => (
          <label key={value} className="flex items-center gap-1.5">
            <input
              type="radio"
              name="theme"
              value={value}
              checked={theme === value}
              onChange={() => choose(value)}
              className="accent-primary"
            />
            {t(key)}
          </label>
        ))}
      </div>
    </>
  );
}
