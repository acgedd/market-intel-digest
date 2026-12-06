/**
 * Shared class groups of the dark theme (colours come from the @theme tokens in index.css).
 * Components use these instead of writing colour classes of their own. Add size and spacing next to them
 * (for example `${BTN} px-3 py-1 text-sm`).
 */

/** Keyboard focus: a 2px light ring (for links and buttons that are not BTN). */
export const FOCUS_RING = "focus:outline-none focus-visible:ring-2 focus-visible:ring-focus";
const FOCUS = FOCUS_RING;

/** Neutral button: thin border, light text, a slightly lighter background on hover, a small press. */
export const BTN =
  `rounded-md border border-line-strong text-fg enabled:hover:bg-fg/5 motion-safe:active:scale-[.97] ` +
  `transition-[background-color,scale] duration-200 ${FOCUS} disabled:cursor-not-allowed disabled:border-line disabled:text-fg-sub`;

/** The main button of a page: the same, one weight heavier (buttons do not get a colour). */
export const BTN_STRONG = `${BTN} font-semibold`;

/** The selected button of a segmented control (and a finished state such as 「已採用」). */
export const SEG_ON = "bg-fg text-canvas";

export const INPUT = `bg-surface border border-line-strong text-fg rounded-md ${FOCUS}`;

export const CARD = "rounded-xl border border-line bg-surface px-5 py-[18px]";

/** Error and warning lines fade in (CSS, so the reduced-motion rule in index.css turns it off). No shake. */
export const ALERT_DANGER = "animate-fade-in rounded-lg bg-danger-base/20 px-3 py-2.5 text-sm text-danger";
export const ALERT_WARN = "animate-fade-in rounded-lg bg-warn-base/18 px-3 py-2.5 text-sm text-warn";

/** A success line next to a control (「已儲存」 and the like): fades in. */
export const FADE_IN = "animate-fade-in";

/**
 * Success toasts (lib/toasts.tsx): bottom right on a wide screen, top centre under the header on a phone (the
 * newest nearest the edge, so an older card leaving does not move the others). Only the cards take clicks.
 */
export const TOAST_VIEWPORT =
  "pointer-events-none fixed inset-x-4 top-16 z-40 flex flex-col-reverse items-center gap-2 " +
  "md:inset-x-auto md:top-auto md:right-6 md:bottom-6 md:flex-col md:items-end";
export const TOAST =
  "pointer-events-auto flex max-w-sm cursor-default items-center gap-2 rounded-xl border border-line-strong " +
  "bg-surface px-4 py-3 text-sm text-fg tabular-nums";

/** Labels: a soft tint, no border. */
export const CHIP = "bg-chip text-fg";
export const CHIP_DANGER = "bg-danger-base/16 text-danger";
export const CHIP_WARN = "bg-warn-base/16 text-warn";
/** Only for relevance 高 and 中. */
export const CHIP_HIGH = "bg-sage/14 text-sage";
export const CHIP_MID = "bg-sand/14 text-sand";

export const LINK = "text-fg underline underline-offset-3";

export const PAGE_TITLE = "font-title text-[22px] font-semibold";

/**
 * A card that no longer matches the filter. 85% keeps every text above 4.5:1: at 75% the sage and sand
 * relevance tags fall below it (about 3.9 and 4.1).
 */
export const FADED = "opacity-85";
