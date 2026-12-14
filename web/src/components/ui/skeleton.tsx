import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  const classes = cn("animate-shimmer rounded-card bg-muted/70", className);
  return <div data-testid="skeleton" className={classes} />;
}
