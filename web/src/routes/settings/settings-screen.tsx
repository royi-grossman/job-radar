import { Moon, Sun } from "lucide-react";
import { useState } from "react";
import { Card } from "../../components/card";
import { PageHeader } from "../../components/page-header";
import { applyTheme, loadTheme, saveTheme, type Theme } from "../../lib/theme";
import { t } from "../../strings/t";
import { ProfileSection } from "./profile-section";

const THEMES = [
  ["dark", "settings.dark", Moon],
  ["light", "settings.light", Sun],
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
      <PageHeader title={t("settings.title")} />
      <Card className="flex max-w-xl flex-col gap-4">
        <div>
          <h2 className="font-medium">{t("settings.appearance")}</h2>
          <p className="text-sm text-muted-foreground">{t("settings.themeHint")}</p>
        </div>
        <div role="radiogroup" aria-label={t("settings.theme")} className="grid grid-cols-2 gap-3">
          {THEMES.map(([value, key, Icon]) => (
            <label
              key={value}
              className="flex cursor-pointer items-center gap-3 rounded-xl border bg-muted/40 p-4 transition-colors hover:bg-accent has-checked:border-primary has-checked:bg-accent has-checked:glow has-focus-visible:ring-2 has-focus-visible:ring-ring"
            >
              <input
                type="radio"
                name="theme"
                value={value}
                checked={theme === value}
                onChange={() => choose(value)}
                className="sr-only"
              />
              <Icon aria-hidden="true" className="size-5 text-primary" />
              {t(key)}
            </label>
          ))}
        </div>
      </Card>
      <div className="mt-4">
        <ProfileSection />
      </div>
    </>
  );
}
