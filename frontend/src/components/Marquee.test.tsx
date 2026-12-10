import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Marquee } from "./Marquee";
import { MetricCard } from "./MetricCard";
import { Sparkles } from "lucide-react";

let sizes = { scroll: 100, client: 100 };
let ro: (() => void)[] = [];
beforeEach(() => {
  sizes = { scroll: 100, client: 100 };
  ro = [];
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockImplementation(() => sizes.scroll);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(() => sizes.client);
  vi.stubGlobal("ResizeObserver", class {
    constructor(cb: () => void) { ro.push(cb); }
    observe() {}
    disconnect() {}
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const media = (reduce: boolean) => vi.stubGlobal("matchMedia", (q: string) => ({ matches: reduce && q.includes("reduce"), addEventListener() {}, removeEventListener() {} }));

test("text that fits renders plain, without the animation class", () => {
  render(<Marquee>Short title</Marquee>);
  expect(screen.getByText("Short title").parentElement).not.toHaveClass("mq-on");
});

test("text that overflows gets the animation class and the measured distance", () => {
  sizes = { scroll: 260, client: 100 };
  render(<Marquee>A very long job title that does not fit</Marquee>);
  const box = screen.getByText(/very long job title/).parentElement!;
  expect(box).toHaveClass("mq-on");
  expect(box.style.getPropertyValue("--mq-x")).toBe("-160px");
  expect(box.style.getPropertyValue("--mq-dur")).toBe("11.00s"); // 2 x 160px / 40 + 2 x 1.5 s
});

test("a resize that makes the text fit again stops the animation", () => {
  sizes = { scroll: 260, client: 100 };
  render(<Marquee>Resizable text</Marquee>);
  expect(screen.getByText("Resizable text").parentElement).toHaveClass("mq-on");
  sizes = { scroll: 100, client: 300 };
  act(() => ro.forEach((cb) => cb()));
  expect(screen.getByText("Resizable text").parentElement).not.toHaveClass("mq-on");
});

test("with reduced motion it never animates", () => {
  media(true);
  sizes = { scroll: 260, client: 100 };
  render(<Marquee>Long text but reduced motion</Marquee>);
  expect(screen.getByText(/reduced motion/).parentElement).not.toHaveClass("mq-on");
});

test("the text is in the accessible name exactly once", () => {
  sizes = { scroll: 260, client: 100 };
  render(<a href="/x"><Marquee>Senior Engineer at Acme</Marquee></a>);
  expect(screen.getAllByText("Senior Engineer at Acme")).toHaveLength(1);
  expect(screen.getByRole("link", { name: "Senior Engineer at Acme" })).toBeInTheDocument();
});

test("a metric counts up and settles on the final value, which screen readers get at once", async () => {
  media(false);
  const { container } = render(<MetricCard icon={Sparkles} label="Total" value={42} />);
  expect(screen.getByText("42")).toHaveClass("sr-only");
  const cu = container.querySelector(".cu")!;
  expect(cu).toHaveAttribute("aria-hidden", "true");
  await vi.waitFor(() => expect(cu.getAttribute("data-v")).toBe("42"), { timeout: 2000 });
});

test("a metric with reduced motion shows the final value immediately", () => {
  media(true);
  const { container } = render(<MetricCard icon={Sparkles} label="Total" value={7} />);
  expect(container.querySelector(".cu")).toHaveAttribute("data-v", "7");
});
