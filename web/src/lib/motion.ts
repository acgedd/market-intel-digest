/**
 * Motion values of the whole site. Components take their
 * timings and curve from here: short (0.15-0.25 s) and one decelerating curve, so the site moves as one system.
 * Simple one-off fade-ins are CSS (`animate-fade-in` in index.css), which the reduced-motion rule turns off;
 * toasts, the check mark, staggered cards and number changes use the `motion` package (m.* inside LazyMotion).
 */
import { useReducedMotion, type Transition } from "motion/react";

/** Expo-out: quick start, long soft stop (the feel taken from buck.co). */
export const EASE_OUT = [0.16, 1, 0.3, 1] as const;

/** Seconds. Every motion of the site is one of these. */
export const DUR = { fast: 0.15, base: 0.2, slow: 0.25 } as const;

/** A toast stays this long after its last success (paused while the pointer is on it). */
export const TOAST_MS = 3000;
/** At most this many toasts at once; a new kind pushes out the oldest. */
export const MAX_TOASTS = 3;
/** The in-place check mark stays this long before it fades. */
export const TICK_MS = 1500;
/** Curate cards: the first this many fade in one after another, this far apart (seconds). */
export const STAGGER_CARDS = 10;
export const STAGGER_STEP = 0.02;

export const ease = (duration: number = DUR.base): Transition => ({ duration, ease: EASE_OUT });

type Start = Record<string, number | string>;

/**
 * The start of an enter motion, without movement when the system asks for reduced motion (motion.feature M-12).
 * MotionConfig reducedMotion="user" skips the movement itself, but the first frame would still be drawn at the
 * start position (8px low, a title under its mask) and then jump: dropping x, y and scale here avoids that jump.
 * `false` (no enter motion) stays `false`.
 */
export function useStart<T extends Start | false>(start: T): T {
  const reduce = useReducedMotion();
  if (!reduce || start === false) return start;
  const { x: _x, y: _y, scale: _scale, ...rest } = start as Start;
  return rest as T;
}

/** A page's content when the address changes: fade in and rise 4px. */
export const PAGE_ENTER = {
  initial: { opacity: 0, y: 4 },
  animate: { opacity: 1, y: 0 },
  transition: ease(DUR.fast),
} as const;

/** Toasts: rise 8px in; fade out. */
export const TOAST_MOTION = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, transition: ease(DUR.fast) },
  transition: ease(DUR.base),
} as const;

/**
 * The side menu opening and closing: its width grows from 0 to 13rem (the page beside it follows) and it fades in;
 * closing is the same backwards. The menu's content keeps its full width and is clipped, so the text never wraps.
 * Width is not a transform, so MotionConfig reducedMotion="user" would still animate it: SIDEBAR_STILL is used then.
 */
export const SIDEBAR_MOTION = {
  initial: { width: "0rem", opacity: 0 },
  animate: { width: "13rem", opacity: 1 },
  exit: { width: "0rem", opacity: 0 },
  transition: ease(DUR.slow),
} as const;
export const SIDEBAR_STILL: Transition = { duration: 0 };

/** A number that changed: the new value fades in from 3px below. */
export const NUMBER_ENTER = {
  initial: { opacity: 0, y: 3 },
  animate: { opacity: 1, y: 0 },
  transition: ease(DUR.base),
} as const;
