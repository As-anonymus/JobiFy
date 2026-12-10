import { useLayoutEffect, useRef, type ReactNode } from "react";

/** Sticky bars on screen now (a screen has one; counted so an overlap during a route change is safe). */
let mounted = 0;

/** Action buttons pinned to the bottom of a scrolling screen. While one is on screen, body has
 * `has-sticky-bar` and `--sticky-bar-h` holds its height, which lifts the toast above it (theme.css). */
export function StickyBar({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = ref.current!;
    const root = document.documentElement.style;
    const measure = () => root.setProperty("--sticky-bar-h", `${el.offsetHeight}px`);
    mounted++;
    document.body.classList.add("has-sticky-bar");
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(el);
    return () => {
      observer?.disconnect();
      if (--mounted > 0) return;
      document.body.classList.remove("has-sticky-bar");
      root.removeProperty("--sticky-bar-h");
    };
  }, []);
  return (
    <div className="sticky-bar" ref={ref}>
      {children}
    </div>
  );
}
