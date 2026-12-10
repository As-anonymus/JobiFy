import type { ReactNode } from "react";

/** Action buttons pinned to the bottom of a scrolling screen. */
export function StickyBar({ children }: { children: ReactNode }) {
  return <div className="sticky-bar">{children}</div>;
}
