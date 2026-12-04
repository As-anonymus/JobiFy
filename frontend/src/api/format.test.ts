import { expect, test } from "vitest";
import { relativeTime } from "./format";

const NOW = new Date("2026-12-04T12:00:00Z").getTime();

test("relativeTime renders minutes, hours and days", () => {
  expect(relativeTime("2026-12-04T11:55:00Z", NOW)).toBe("5m");
  expect(relativeTime("2026-12-04T09:00:00Z", NOW)).toBe("3h");
  expect(relativeTime("2026-12-01T12:00:00Z", NOW)).toBe("3d");
});

test("relativeTime clamps the future to 0m and switches units at the boundaries", () => {
  expect(relativeTime("2026-12-04T12:05:00Z", NOW)).toBe("0m");
  expect(relativeTime("2026-12-04T11:00:00Z", NOW)).toBe("1h");
  expect(relativeTime("2026-12-03T12:00:00Z", NOW)).toBe("1d");
});
