import type { ReactNode } from "react";

/** The title of a screen, with an optional line under it and actions at the end. */
export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-3">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {subtitle && (
          <p className="max-w-3xl text-sm text-pretty text-muted-foreground">{subtitle}</p>
        )}
      </div>
      {actions}
    </header>
  );
}
