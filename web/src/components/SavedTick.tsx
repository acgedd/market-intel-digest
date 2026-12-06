import * as m from "motion/react-m";
import { DUR, EASE_OUT, TICK_MS, useStart } from "../lib/motion";
import { useReducedMotion } from "motion/react";
import { CheckMark } from "../lib/toasts";

/**
 * The in-place half of a success (docs/features/motion.feature M-01, M-05): a check next to the control that was
 * used. Each time `signal` goes up (one more success), the check draws itself, stays 1.5 s and fades. It keeps
 * its 16px place, so nothing next to it moves. Hidden from screen readers: the toast says the same in words.
 * One keyframed animation, no timer: a new success (a new key) starts it again from the beginning.
 */
const TOTAL = TICK_MS / 1000 + DUR.base; // shown 1.5 s, then a 0.2 s fade
const SHOWN = DUR.base / TOTAL;
export default function SavedTick({ signal, className = "" }: { signal: number; className?: string }) {
  const start = useStart({ opacity: 0, scale: 0.8 });
  const reduce = useReducedMotion();
  return (
    <span aria-hidden="true" className={`inline-flex w-4 shrink-0 items-center justify-center text-fg ${className}`}>
      {signal > 0 && (
        <m.span
          key={signal}
          data-testid="saved-tick"
          className="inline-flex"
          initial={start}
          animate={reduce ? { opacity: [0, 1, 1, 0] } : { opacity: [0, 1, 1, 0], scale: [0.8, 1, 1, 1] }}
          transition={{ duration: TOTAL, times: [0, SHOWN, 1 - SHOWN, 1], ease: EASE_OUT }}
        >
          <CheckMark />
        </m.span>
      )}
    </span>
  );
}
