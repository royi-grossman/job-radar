import { Tabs as TabsPrimitive } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export const Tabs = TabsPrimitive.Root;
export const TabsContent = TabsPrimitive.Content;

export function TabsList({ className, ...props }: ComponentProps<typeof TabsPrimitive.List>) {
  const classes = cn("inline-flex gap-1 rounded-lg bg-muted p-1", className);
  return <TabsPrimitive.List className={classes} {...props} />;
}

const TRIGGER =
  "rounded-md px-3 py-1 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=active]:bg-card data-[state=active]:font-medium";

export function TabsTrigger({ className, ...props }: ComponentProps<typeof TabsPrimitive.Trigger>) {
  return <TabsPrimitive.Trigger className={cn(TRIGGER, className)} {...props} />;
}
