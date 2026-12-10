import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { applyTheme, initTheme, readTheme, setTheme } from "./theme";

const attr = () => document.documentElement.getAttribute("data-theme");

function stubSystem(dark: boolean) {
  let cb: (() => void) | null = null;
  const mq = { matches: dark, addEventListener: (_: string, f: () => void) => (cb = f) };
  vi.stubGlobal("matchMedia", () => mq);
  return (next: boolean) => {
    mq.matches = next;
    cb?.();
  };
}

beforeEach(() => localStorage.clear());
afterEach(() => document.documentElement.removeAttribute("data-theme"));

test("defaults to dark with nothing saved", () => {
  expect(readTheme()).toBe("dark");
  applyTheme();
  expect(attr()).toBe("dark");
});

test("a garbage saved value falls back to dark", () => {
  for (const v of ["", "blue", "LIGHT", "null", "1"]) {
    localStorage.setItem("theme", v);
    expect(readTheme(), v).toBe("dark");
    applyTheme();
    expect(attr(), v).toBe("dark");
  }
});

test("light, dark and system switch live and persist", () => {
  stubSystem(false);
  setTheme("light");
  expect(attr()).toBe("light");
  expect(localStorage.getItem("theme")).toBe("light");
  setTheme("dark");
  expect(attr()).toBe("dark");
  setTheme("system");
  expect(attr()).toBe("light"); // the OS is light
  expect(readTheme()).toBe("system");
});

test("system follows the OS while chosen, and only then", () => {
  const flip = stubSystem(true);
  localStorage.setItem("theme", "system");
  initTheme();
  expect(attr()).toBe("dark");
  flip(false);
  expect(attr()).toBe("light");
  setTheme("dark");
  flip(false);
  expect(attr()).toBe("dark"); // fixed choice ignores the OS
});

test("a saved light theme is applied by initTheme", () => {
  localStorage.setItem("theme", "light");
  initTheme();
  expect(attr()).toBe("light");
});
