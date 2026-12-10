// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

// Read from disk: vitest blanks CSS imports (even `?raw`) unless CSS processing is turned on.
const css = readFileSync(new URL("./theme.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

/** The custom properties in the first block whose selector is `sel`. */
function block(src: string, sel: string): string {
  const at = src.indexOf(`${sel} {`);
  return at < 0 ? "" : /\{([^}]*)\}/.exec(src.slice(at))?.[1] ?? "";
}
function tokens(src: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const m of src.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) out[m[1]] = m[2].trim();
  return out;
}

const shared = tokens(block(css, ":root"));
const lightSrc = block(css, '[data-theme="light"]');
const darkSrc = block(css, '[data-theme="dark"]');
const light = { ...shared, ...tokens(lightSrc) };
const dark = { ...shared, ...tokens(darkSrc) };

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
  expect(tokens(lightSrc)["--st-applied"]).not.toBe(tokens(darkSrc)["--st-applied"]);
});

test("spacing, radius and shadow tokens use the design values", () => {
  expect([1, 2, 3, 4, 5, 6].map((i) => shared[`--space-${i}`])).toEqual(["4px", "8px", "16px", "24px", "32px", "48px"]);
  expect(shared["--radius-card"]).toBe("12px");
  expect(shared["--radius-chip"]).toBe("14px");
  expect(shared["--shadow-card"]).toBe("0 1px 3px rgba(0,0,0,.08)");
});

test("the button focus ring layers on each variant's own shadow instead of replacing it", () => {
  const rule = (sel: string) => new RegExp(`(^|\\n)${sel.replace(/[.:]/g, (c) => `\\${c}`)}\\s*\\{([^}]*)\\}`).exec(css)?.[2] ?? "";
  expect(rule(".btn:focus-visible")).not.toMatch(/(^|[\s;])box-shadow\s*:/);
  expect(rule(".btn:focus-visible")).toContain("--btn-ring");
  expect(rule(".btn")).toMatch(/box-shadow:\s*var\(--btn-ring[^;]*var\(--btn-sh/);
  expect(rule(".btn.pri")).toContain("--btn-sh: var(--btn-shadow)");
  expect(rule(".btn.sec")).toContain("--btn-sh: inset 0 0 0 1px var(--line)");
});

test("each theme sets color-scheme so iOS draws pickers and selects to match", () => {
  expect(lightSrc).toMatch(/(^|[\s;])color-scheme:\s*light\s*;/);
  expect(darkSrc).toMatch(/(^|[\s;])color-scheme:\s*dark\s*;/);
});

test("dark uses the spec palette", () => {
  expect(dark["--bg"]).toBe("#090b14");
  expect(dark["--sidebar"]).toBe("#101421");
  expect(dark["--surface"]).toBe("#171c2b");
  expect(dark["--elevated"]).toBe("#1d2435");
  expect(dark["--accent"]).toBe("#748bff");
  expect(dark["--violet"]).toBe("#a78bfa");
  expect(dark["--ok"]).toBe("#34d399");
  expect(dark["--warn"]).toBe("#fbbf24");
  expect(dark["--text"]).toBe("#f4f5fa");
  expect(dark["--muted"]).toBe("#929bb0");
});

/** [foreground, background] token pairs that carry text, each at least 4.5:1 in both themes. */
const TEXT_PAIRS: [string, string][] = [
  ["--text", "--bg"], ["--text", "--surface"], ["--text", "--surface2"], ["--text", "--elevated"], ["--text", "--sidebar"], ["--text", "--fill"],
  ["--muted", "--bg"], ["--muted", "--surface"], ["--muted", "--surface2"], ["--muted", "--elevated"], ["--muted", "--sidebar"], ["--muted", "--fill"],
  ["--accent", "--surface"], ["--accent", "--accent-soft"], ["--accent", "--bg"], ["--accent", "--sidebar"],
  ["--violet", "--violet-soft"], ["--violet", "--surface"],
  ["--ok-text", "--ok-soft"], ["--ok-text", "--surface"], ["--warn-text", "--warn-soft"], ["--warn-text", "--surface"],
  ["--bad-text", "--bad-soft"], ["--bad-text", "--surface"],
  ["--st-applied", "--surface2"], ["--st-interview", "--surface2"], ["--st-offer", "--surface2"], ["--st-rejected", "--surface2"], ["--st-needs", "--surface2"],
  ["--on-accent", "--accent"], ["--on-accent", "--violet"],
];

test("text pairs meet AA (4.5:1) in the light and the dark token set", () => {
  for (const [mode, t] of [["light", light], ["dark", dark]] as const) {
    for (const [fg, bg] of TEXT_PAIRS) {
      expect(t[fg], `${mode} ${fg} defined`).toBeDefined();
      expect(t[bg], `${mode} ${bg} defined`).toBeDefined();
      expect(contrast(t[fg], t[bg]), `${mode} ${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast("#ffffff", t["--badge"]), `${mode} badge text`).toBeGreaterThanOrEqual(4.5);
  }
});

test("the dark set has every token the light set has", () => {
  for (const name of Object.keys(tokens(lightSrc))) expect(tokens(darkSrc)[name], `dark ${name}`).toBeDefined();
});

test("the toast sits above a sticky bar", () => {
  const rules = [...css.matchAll(/(^|\n)\s*\.toast\s*\{([^}]*)\}/g)].map((m) => m[2]);
  expect(rules.length).toBeGreaterThan(0);
  for (const r of rules.filter((r) => /bottom\s*:/.test(r))) expect(r).toMatch(/bottom:[^;]*var\(--sticky-bar-h,\s*0px\)/);
});
