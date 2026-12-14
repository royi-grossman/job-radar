import type { LucideIcon } from "lucide-react";
import { CountUp } from "../../components/count-up";

export function CountCard(props: {
  field: string;
  label: string;
  value: number;
  icon: LucideIcon;
}) {
  const { icon: Icon } = props;
  return (
    <div
      data-testid={`count-card-${props.field}`}
      className="surface group relative flex flex-col gap-3 overflow-hidden rounded-card p-4"
    >
      <span
        aria-hidden="true"
        className="pointer-events-none absolute -top-10 end-[-2rem] size-28 rounded-full bg-brand opacity-[0.12] blur-2xl transition-opacity group-hover:opacity-25"
      />
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <span className="grid size-7 place-items-center rounded-lg bg-accent text-primary">
          <Icon aria-hidden="true" className="size-4" />
        </span>
        {props.label}
      </div>
      <div data-testid="count-value" className="text-3xl font-semibold tracking-tight tabular-nums">
        <CountUp value={props.value} />
      </div>
    </div>
  );
}
