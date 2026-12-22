import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { mockFetch, renderAt } from "../test/setup";

const EMPTY = { weeks: 4, since_scanlog: null, per_week: [], rates: { reply: null, interview: null, offer: null }, prev_rates: { reply: null, interview: null, offer: null }, sources: [] };
const job = (id: number) => ({ id, portal: "instahyre", title: `Data Scientist ${id}`, company: "Acme", url: `https://x.example/${id}`, location: "Hyderabad", labels: ["location"] });
const REPORT = {
  days: 14, total: 7, reasons: [{ reason: "location", label: "location", count: 6 }, { reason: "several", label: "more than one reason", count: 1 }],
  suggestions: [{ id: "1:locations:Hyderabad", profile: "DS", gain: 6, text: "6 jobs were in Hyderabad, which is not in your locations.", button: "Add Hyderabad" }],
  jobs: [1, 2, 3, 4, 5, 6, 7].map(job),
};
const routes = (over: object = {}) => ({ "/api/me": { email: "o@example.com" }, "/api/analytics?weeks=4": EMPTY, "/api/analytics/filtered": REPORT, ...over });

test("why jobs were filtered out, with the jobs behind it", async () => {
  mockFetch(routes());
  renderAt("/analytics");
  const box = await screen.findByRole("region", { name: "Filtered out" });
  expect(box).toHaveTextContent("7 jobs in the last 14 days, each counted once.");
  expect(within(box).getAllByRole("link")).toHaveLength(5);
  await userEvent.click(within(box).getByRole("button", { name: "Show 7 jobs" }));
  expect(within(box).getAllByRole("link")).toHaveLength(7);
});

test("a suggestion changes the profile and the list follows", async () => {
  const calls = mockFetch(routes({ "POST /api/analytics/filtered/apply": { ...REPORT, total: 0, reasons: [], suggestions: [], jobs: [] } }));
  renderAt("/analytics");
  await userEvent.click(await screen.findByRole("button", { name: "Add Hyderabad" }));
  await waitFor(() => expect(screen.getByRole("region", { name: "Filtered out" })).toHaveTextContent("None in the last 14 days"));
  expect(calls.some(([m, u]) => m === "POST" && u === "/api/analytics/filtered/apply")).toBe(true);
  expect(screen.getByText(/The next scan brings these jobs/)).toBeInTheDocument();
});
