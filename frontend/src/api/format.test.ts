import { expect, test } from "vitest";
import { chipLabel, firstName, lastScanLabel, nextScanLabel, relativeTime } from "./format";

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

test("nextScanLabel says overdue when the earliest scan time has passed", () => {
  const past = new Date(Date.now() - 5 * 60000).toISOString();
  const future = new Date(Date.now() + 10 * 60000).toISOString();
  expect(nextScanLabel([{ next_scan_at: past }])).toBe("scan overdue");
  expect(nextScanLabel([{ next_scan_at: future }, { next_scan_at: past }])).toBe("scan overdue");
  expect(nextScanLabel([{ next_scan_at: future }])).toBe("next scan in 10 min");
});

test("lastScanLabel shows time since the last scan, or that none ran yet", () => {
  expect(lastScanLabel("2026-12-04T11:40:00Z", NOW)).toBe("Last scan 20m ago");
  expect(lastScanLabel("2026-12-04T09:00:00Z", NOW)).toBe("Last scan 3h ago");
  expect(lastScanLabel(null, NOW)).toBe("No scan yet");
});

test("chipLabel shows stored values in proper case", () => {
  expect(["naukri", "full_time", "hybrid", "remote", "office", "contract"].map(chipLabel)).toEqual([
    "Naukri", "Full-time", "Hybrid", "Remote", "Office", "Contract",
  ]);
  expect(chipLabel("some_thing")).toBe("Some thing");
  expect(chipLabel("₹30-40 LPA")).toBe("₹30-40 LPA");
});

test("firstName takes the email's local part without digits, in title case", () => {
  expect(firstName("jane.doe42@gmail.com")).toBe("Jane");
  expect(firstName("OWNER@example.com")).toBe("Owner");
  expect(firstName("12345@example.com")).toBeNull();
  expect(firstName(undefined)).toBeNull();
});
