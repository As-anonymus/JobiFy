import { useCallback, useRef } from "react";

/**
 * The sliding block of a segmented control (.seg): measures the chosen button and hands its place to CSS as
 * --x / --w, so one block glides between segments of any width. It follows class changes on the buttons and the
 * control's own size. Until it has measured (and in tests, where nothing lays out), the chosen button paints itself.
 */
export function useSegInd<T extends HTMLElement>() {
  const stop = useRef<(() => void) | null>(null);
  return useCallback((el: T | null) => {
    stop.current?.();
    stop.current = null;
    if (!el || typeof ResizeObserver !== "function") return;
    let frame = 0;
    const place = () => {
      const on = el.querySelector<HTMLElement>(":scope > button.on");
      if (!on || on.offsetWidth === 0) {
        el.classList.remove("ind-on");
        return;
      }
      el.style.setProperty("--x", `${on.offsetLeft}px`);
      el.style.setProperty("--w", `${on.offsetWidth}px`);
      if (!el.classList.contains("ind-on")) {
        el.classList.add("ind-on"); // first placement: no slide in from the left edge
        frame = requestAnimationFrame(() => el.classList.add("ind-anim"));
      }
    };
    place();
    const mo = new MutationObserver(place);
    mo.observe(el, { subtree: true, attributes: true, attributeFilter: ["class"], childList: true });
    const ro = new ResizeObserver(place);
    ro.observe(el);
    stop.current = () => {
      mo.disconnect();
      ro.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);
}
