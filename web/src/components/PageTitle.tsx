import * as m from "motion/react-m";
import type { ReactNode } from "react";
import { DUR, ease, useStart } from "../lib/motion";
import { PAGE_TITLE } from "../lib/ui";

/**
 * A page title that rises into view from under a mask when the page opens (docs/features/motion.feature M-16,
 * the buck.co feel). The mask is the h1 itself (overflow hidden), so the text never shows outside its line.
 * With reduced motion the rise is dropped by MotionConfig and the title just appears.
 */
export default function PageTitle({ children, className = "" }: { children: ReactNode; className?: string }) {
  const start = useStart({ y: "100%" });
  return (
    <h1 className={`${PAGE_TITLE} overflow-hidden ${className}`}>
      <m.span className="block" initial={start} animate={{ y: 0 }} transition={ease(DUR.slow)}>
        {children}
      </m.span>
    </h1>
  );
}
