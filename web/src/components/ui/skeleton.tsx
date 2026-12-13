import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  const classes = cn("animate-pulse rounded-md bg-muted", className);
  return <div data-testid="skeleton" className={classes} />;
}
