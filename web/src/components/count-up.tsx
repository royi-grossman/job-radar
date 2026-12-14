import { animate, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

const NUMBER = new Intl.NumberFormat("en-US");

/** A number that counts up to each new value, unless motion is reduced. */
export function CountUp({ value }: { value: number }) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(0);
  const current = useRef(0);
  useEffect(() => {
    if (reduced) {
      current.current = value;
      return;
    }
    const controls = animate(current.current, value, {
      duration: 0.9,
      ease: [0.16, 1, 0.3, 1],
      onUpdate: (next) => {
        current.current = next;
        setShown(Math.round(next));
      },
    });
    return () => controls.stop();
  }, [value, reduced]);
  return NUMBER.format(reduced ? value : shown);
}
