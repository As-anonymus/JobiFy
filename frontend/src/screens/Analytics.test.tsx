import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { mockFetch, renderAt } from "../test/setup";

const ME = { "/api/me": { email: "o@example.com" } };
const data = (weeks: number, over: object = {}) => ({
  weeks,
  since_scanlog: "2026-12-01",
  per_week: Array.from({ length: weeks }, (_, i) => ({ week_start: `2026-11-${String(2 + (i % 4) * 7).padStart(2, "0")}`, applied: i + 1, replies: i })),
  rates: { reply: 0.25, interview: 0.1, offer: null },
  prev_rates: { reply: 0.2, interview: 0.15, offer: null },
  sources: [{ label: "Naukri", found: 120, matched: 14, applied: 8, replies: 2, interviews: 1 }, { label: "LinkedIn", found: null, matched: 3, applied: 0, replies: 0, interviews: 0 }],
  ...over,
});

test("rates show change against the previous period, and a null rate shows a dash", async () => {
  mockFetch({ ...ME, "/api/analytics?weeks=4": data(4) });
  renderAt("/analytics");
  const reply = await screen.findByRole("group", { name: "Reply rate" });
  expect(reply).toHaveTextContent("25%");
  expect(reply).toHaveTextContent("▲ 5 pts vs previous");
  expect(screen.getByRole("group", { name: "Interview conversion" })).toHaveTextContent("▼ 5 pts vs previous");
  const offer = screen.getByRole("group", { name: "Offer rate" });
  expect(offer).toHaveTextContent("—");
});

test("switching the range refetches", async () => {
  const calls = mockFetch({ ...ME, "/api/analytics?weeks=4": data(4), "/api/analytics?weeks=12": data(12) });
  renderAt("/analytics");
  await screen.findByRole("group", { name: "Reply rate" });
  await userEvent.click(screen.getByRole("button", { name: "12 weeks" }));
  await waitFor(() => expect(calls.some(([, u]) => u === "/api/analytics?weeks=12")).toBe(true));
  await waitFor(() => expect(within(screen.getByRole("figure", { name: "Applications per week" }).querySelector("table")!).getAllByRole("row")).toHaveLength(13));
});

test("each chart has a hidden table with its numbers", async () => {
  mockFetch({ ...ME, "/api/analytics?weeks=4": data(4) });
  renderAt("/analytics");
  await screen.findByRole("group", { name: "Reply rate" });
  for (const [name, unit] of [["Applications per week", "applications"], ["Recruiter replies per week", "replies"]]) {
    const table = screen.getByRole("figure", { name }).querySelector("table")!;
    expect(table).toHaveClass("sr-only");
    expect(within(table).getByRole("columnheader", { name: unit })).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(5);
  }
});

test("tooltips appear on focus and on tap", async () => {
  mockFetch({ ...ME, "/api/analytics?weeks=4": data(4) });
  renderAt("/analytics");
  await screen.findByRole("group", { name: "Reply rate" });
  const bars = screen.getAllByLabelText(/: \d+ applications$/);
  fireEvent.focus(bars[1]);
  expect(await screen.findByRole("status")).toHaveTextContent(/: 2 applications$/);
  fireEvent.blur(bars[1]);
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  const dots = screen.getAllByLabelText(/: \d+ replies$/);
  fireEvent.click(dots[3]);
  expect(await screen.findByRole("status")).toHaveTextContent(/: 3 replies$/);
  fireEvent.click(dots[3]);
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});

test("the per-source table shows dashes for unknown found counts and the since note", async () => {
  mockFetch({ ...ME, "/api/analytics?weeks=4": data(4) });
  renderAt("/analytics");
  const sec = await screen.findByRole("region", { name: "By source" });
  const rows = within(sec).getAllByRole("row");
  expect(rows[1]).toHaveTextContent("Naukri12014821");
  expect(rows[2]).toHaveTextContent("LinkedIn—3000");
  expect(sec).toHaveTextContent("since 1 Dec");
});

test("no data shows the empty state", async () => {
  mockFetch({ ...ME, "/api/analytics?weeks=4": data(4, { per_week: [], sources: [], since_scanlog: null }) });
  renderAt("/analytics");
  expect(await screen.findByText("Nothing to chart yet")).toBeInTheDocument();
});
