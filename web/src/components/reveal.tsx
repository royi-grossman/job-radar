import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";

const STEP_S = 0.05;
const MAX_STEPS = 12;

/** Fades and lifts its content in; `index` staggers siblings. Does nothing when motion is reduced. */
export function Reveal({
  children,
  index = 0,
  className,
}: {
  children: ReactNode;
  index?: number;
  className?: string;
}) {
  const reduced = useReducedMotion();
  return (
    <motion.div
      className={className}
      initial={reduced ? false : { opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{
        duration: 0.35,
        ease: [0.16, 1, 0.3, 1],
        delay: Math.min(index, MAX_STEPS) * STEP_S,
      }}
    >
      {children}
    </motion.div>
  );
}
