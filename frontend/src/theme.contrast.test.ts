// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

// Read from disk: vitest blanks CSS imports (even `?raw`) unless CSS processing is turned on.
const css = readFileSync(new URL("./theme.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

/** The custom properties in the first `:root { … }` block of `src`. */
function tokens(src: string): Record<string, string> {
  const block = /:root\s*\{([^}]*)\}/.exec(src)?.[1] ?? "";
  const out: Record<string, string> = {};
  for (const m of block.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) out[m[1]] = m[2].trim();
  return out;
}

const light = tokens(css);
const darkSrc = /@media\s*\(prefers-color-scheme:\s*dark\)\s*\{([\s\S]*?\})\s*\}/.exec(css)?.[1] ?? "";
const dark = { ...light, ...tokens(darkSrc) };

function luminance(hex: string): number {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) throw new Error(`not a #rrggbb colour: ${hex}`);
  const [r, g, b] = [0, 2, 4].map((i) => {
    const c = parseInt(m[1].slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const STATUS = ["--st-applied", "--st-interview", "--st-offer", "--st-rejected", "--st-needs"];

test("contrast maths matches known pairs", () => {
  expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrast("#777777", "#ffffff")).toBeCloseTo(4.48, 2);
});

test("status tokens meet AA in light and dark", () => {
  for (const [mode, t] of [["light", light], ["dark", dark]] as const) {
    for (const name of STATUS) {
      expect(t[name], `${mode} ${name} defined`).toBeDefined();
      expect(contrast(t[name], t["--surface"]), `${mode} ${name} on --surface`).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast(t["--on-accent"], t["--accent"]), `${mode} --on-accent on --accent`).toBeGreaterThanOrEqual(4.5);
  }
  // Each status has its own dark value, not the light one carried over.
  for (const name of STATUS) expect(tokens(darkSrc)[name], `dark ${name}`).toBeDefined();
});

test("spacing, radius and shadow tokens use the design values", () => {
  expect([1, 2, 3, 4, 5, 6].map((i) => light[`--space-${i}`])).toEqual(["4px", "8px", "16px", "24px", "32px", "48px"]);
  expect(light["--radius-card"]).toBe("12px");
  expect(light["--radius-chip"]).toBe("14px");
  expect(light["--shadow-card"]).toBe("0 1px 3px rgba(0,0,0,.08)");
});

test("the button focus ring layers on each variant's own shadow instead of replacing it", () => {
  const rule = (sel: string) => new RegExp(`(^|\\n)${sel.replace(/[.:]/g, (c) => `\\${c}`)}\\s*\\{([^}]*)\\}`).exec(css)?.[2] ?? "";
  expect(rule(".btn:focus-visible")).not.toMatch(/(^|[\s;])box-shadow\s*:/);
  expect(rule(".btn:focus-visible")).toContain("--btn-ring");
  expect(rule(".btn")).toMatch(/box-shadow:\s*var\(--btn-ring[^;]*var\(--btn-sh/);
  expect(rule(".btn.pri")).toContain("--btn-sh: var(--btn-shadow)");
  expect(rule(".btn.sec")).toContain("--btn-sh: inset 0 0 0 1px var(--line)");
});

test("the first :root lets iOS draw pickers and selects in dark mode", () => {
  const block = /:root\s*\{([^}]*)\}/.exec(css)?.[1] ?? "";
  expect(block).toMatch(/(^|[\s;])color-scheme:\s*light dark\s*;/);
});

test("the toast sits above a sticky bar", () => {
  const rules = [...css.matchAll(/(^|\n)\s*\.toast\s*\{([^}]*)\}/g)].map((m) => m[2]);
  expect(rules.length).toBeGreaterThan(0);
  for (const r of rules.filter((r) => /bottom\s*:/.test(r))) expect(r).toMatch(/bottom:[^;]*var\(--sticky-bar-h,\s*0px\)/);
});
