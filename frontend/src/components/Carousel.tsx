import { Children, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { prefersReducedMotion } from "./Marquee";

const RESUME_MS = 2500; // after a touch ends, wait this long before drifting again

/**
 * An endless, slow, left-moving loop of cards. Each child is rendered once: when the first card has moved fully out
 * on the left it is moved to the end, so the loop has no copies (one accessible name, one set of buttons).
 * It only moves when the cards are wider than the box. Touch, hover and keyboard focus pause it; with reduced motion it
 * is a plain sideways-scrolling row.
 */
export function Carousel({ children, className, speed = 22 }: { children: ReactNode; className?: string; speed?: number }) {
  const items = Children.toArray(children);
  const n = items.length;
  const [start, setStart] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const off = useRef(0);
  const s = n ? start % n : 0;
  const ordered = n ? [...items.slice(s), ...items.slice(0, s)] : items;

  // After a rotation the old first card is gone from the left: apply the reduced offset before the browser paints.
  useLayoutEffect(() => {
    if (track.current) track.current.style.transform = off.current ? `translateX(${-off.current}px)` : "";
  }, [start]);

  useEffect(() => {
    const wrap = box.current, el = track.current;
    if (!wrap || !el || n < 2 || prefersReducedMotion() || typeof requestAnimationFrame !== "function") return;
    let raf = 0, last = 0, held = false, hovered = false, resumeAt = 0, rotating = false;
    const tick = (t: number) => {
      raf = requestAnimationFrame(tick);
      const dt = last ? Math.min((t - last) / 1000, 0.1) : 0;
      last = t;
      if (held || hovered || t < resumeAt || rotating) return;
      if (el.scrollWidth <= wrap.clientWidth + 1) {
        if (off.current) { off.current = 0; el.style.transform = ""; }
        return;
      }
      off.current += speed * dt;
      const first = el.firstElementChild as HTMLElement | null;
      const step = first ? first.offsetWidth + (parseFloat(getComputedStyle(el).columnGap) || 0) : 0;
      if (step > 0 && off.current >= step) {
        off.current -= step;
        rotating = true; // the layout effect applies the new offset with the new order
        setStart((v) => v + 1);
        requestAnimationFrame(() => { rotating = false; });
        return;
      }
      el.style.transform = `translateX(${-off.current}px)`;
    };
    const down = () => { held = true; };
    const up = () => { held = false; resumeAt = performance.now() + RESUME_MS; };
    const enter = () => { hovered = true; };
    const leave = () => { hovered = false; };
    wrap.addEventListener("pointerdown", down);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    wrap.addEventListener("mouseenter", enter);
    wrap.addEventListener("mouseleave", leave);
    wrap.addEventListener("focusin", down);
    wrap.addEventListener("focusout", up);
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      wrap.removeEventListener("pointerdown", down);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      wrap.removeEventListener("mouseenter", enter);
      wrap.removeEventListener("mouseleave", leave);
      wrap.removeEventListener("focusin", down);
      wrap.removeEventListener("focusout", up);
    };
  }, [n, speed]);

  return (
    <div className="carousel" ref={box}>
      <div className={className} ref={track}>{ordered}</div>
    </div>
  );
}
