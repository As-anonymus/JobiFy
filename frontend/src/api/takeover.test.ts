import { describe, expect, test } from "vitest";
import { clampView, isSpecialKey, streamUrl, toPage, zoomView } from "./takeover";

describe("toPage", () => {
  const frame = { w: 1280, h: 900 };
  test("maps a point in the element rect to page CSS pixels", () => {
    const rect = { left: 10, top: 100, width: 320, height: 225 };
    expect(toPage(170, 212.5, rect, frame)).toEqual({ x: 640, y: 450 });
  });
  test("a zoomed and panned rect still maps through its drawn rect", () => {
    // 2x zoom panned so the frame's left edge is 100px off screen: the rect is 640 wide, starting at -100.
    const rect = { left: -100, top: 0, width: 640, height: 450 };
    expect(toPage(220, 225, rect, frame)).toEqual({ x: 640, y: 450 });
  });
  test("outside the frame or before the first frame is null", () => {
    expect(toPage(5, 5, { left: 10, top: 10, width: 100, height: 100 }, frame)).toBeNull();
    expect(toPage(50, 50, { left: 10, top: 10, width: 100, height: 100 }, null)).toBeNull();
  });
});

describe("zoom", () => {
  test("zooms around the point and stays within bounds", () => {
    const v = zoomView({ scale: 1, tx: 0, ty: 0 }, 2, 100, 100, 200, 200);
    expect(v).toEqual({ scale: 2, tx: -100, ty: -100 });
    expect(zoomView(v, 10, 0, 0, 200, 200).scale).toBe(4);
    expect(zoomView(v, 0.1, 0, 0, 200, 200)).toEqual({ scale: 1, tx: 0, ty: 0 });
  });
  test("clamps pan so the frame covers the viewport", () => {
    expect(clampView({ scale: 2, tx: 50, ty: -900 }, 200, 200)).toEqual({ scale: 2, tx: 0, ty: -200 });
  });
});

test("keys and url", () => {
  expect(isSpecialKey("Enter")).toBe(true);
  expect(isSpecialKey("a")).toBe(false);
  expect(streamUrl(7, { protocol: "https:", host: "x.ts.net" })).toBe("wss://x.ts.net/api/takeover/7/stream");
  expect(streamUrl(7, { protocol: "http:", host: "localhost:5173" })).toBe("ws://localhost:5173/api/takeover/7/stream");
});
