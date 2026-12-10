import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

const SPEED = 40; // px per second
const PAUSE = 1.5; // seconds held at each end

export const prefersReducedMotion = () => typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let sheet: CSSStyleSheet | null = null;
const made = new Set<string>();
/** A keyframes rule that holds `pct`% of the cycle at each end; the distance comes from the --mq-x property. */
function keyframes(pct: number): string {
  const name = `mq-${Math.round(pct * 10)}`;
  if (made.has(name)) return name;
  made.add(name);
  try {
    if (!sheet) {
      const el = document.createElement("style");
      document.head.appendChild(el);
      sheet = el.sheet;
    }
    sheet?.insertRule(`@keyframes ${name}{0%,${pct}%{transform:none}50%,${50 + pct}%{transform:translateX(var(--mq-x))}100%{transform:none}}`);
  } catch {
    /* no CSSOM: the text just stays still */
  }
  return name;
}

/**
 * Single-line text that scrolls to its end and back, slowly, when (and only when) it is wider than its box. Otherwise it
 * is plain text. With reduced motion it keeps the ellipsis. The text is rendered once, so it is also the accessible name.
 */
export function Marquee({ children, className }: { children: ReactNode; className?: string }) {
  const box = useRef<HTMLSpanElement>(null);
  const [over, setOver] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setOver(Math.max(0, Math.ceil(el.scrollWidth - el.clientWidth)));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [children]);
  const on = over > 1 && !prefersReducedMotion();
  let style: Record<string, string> | undefined;
  if (on) {
    const travel = over / SPEED;
    const total = 2 * travel + 2 * PAUSE;
    const pct = Math.round((PAUSE / total) * 1000) / 10; // share of the cycle held at each end
    style = { "--mq-x": `-${over}px`, "--mq-dur": `${total.toFixed(2)}s`, "--mq-kf": keyframes(pct) };
  }
  return (
    <span ref={box} className={`mq${on ? " mq-on" : ""}${className ? ` ${className}` : ""}`} style={style}>
      <span className="mq-in">{children}</span>
    </span>
  );
}
