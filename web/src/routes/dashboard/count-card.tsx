import { animate, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

const NUMBER = new Intl.NumberFormat("en-US");

/** A number that counts up to each new value, unless motion is reduced. */
function CountUp({ value }: { value: number }) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(0);
  const current = useRef(0);
  useEffect(() => {
    if (reduced) {
      current.current = value;
      return;
    }
    const controls = animate(current.current, value, {
      duration: 0.8,
      onUpdate: (next) => {
        current.current = next;
        setShown(Math.round(next));
      },
    });
    return () => controls.stop();
  }, [value, reduced]);
  return NUMBER.format(reduced ? value : shown);
}

export function CountCard(props: { field: string; label: string; value: number }) {
  return (
    <div data-testid={`count-card-${props.field}`} className="rounded-lg border bg-card p-4">
      <div className="text-sm text-muted-foreground">{props.label}</div>
      <div data-testid="count-value" className="text-3xl font-semibold tabular-nums">
        <CountUp value={props.value} />
      </div>
    </div>
  );
}
