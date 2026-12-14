import { Progress as ProgressPrimitive } from "radix-ui";

/** A bar filled to `value` of `max`; a value past the target shows as full. */
export function Progress({ value, max, label }: { value: number; max: number; label: string }) {
  const filled = Math.min(value, max);
  return (
    <ProgressPrimitive.Root
      aria-label={label}
      value={filled}
      max={max}
      className="h-2 overflow-hidden rounded-full bg-muted"
    >
      <ProgressPrimitive.Indicator
        className="h-full rounded-full bg-brand transition-[width] duration-500"
        style={{ width: `${max > 0 ? (filled / max) * 100 : 0}%` }}
      />
    </ProgressPrimitive.Root>
  );
}
