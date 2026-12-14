import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

/** A raised panel with a soft border; the building block of every screen. */
export function Card({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("surface rounded-card p-5", className)} {...props} />;
}

/** The small heading of a card. */
export function CardTitle({ className, ...props }: ComponentProps<"h2">) {
  return (
    <h2
      className={cn("text-sm font-medium tracking-wide text-muted-foreground", className)}
      {...props}
    />
  );
}
