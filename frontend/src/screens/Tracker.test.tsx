import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { DETAIL_APPLIED, HOME_FIXTURE, TRACKER_LIST } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const ME = { "/api/me": { email: "o@example.com" } };
const EMPTY = { items: [], counts: TRACKER_LIST.counts };

test("lists rows with chips, relative time and counts", async () => {
  mockFetch({ ...ME, "/api/applications?filter=all&q=": TRACKER_LIST });
  renderAt("/tracker");
  expect(await screen.findByText("Senior Python Engineer · Zeta")).toBeInTheDocument();
  expect(screen.getByText("Mail sent")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Interview 1" })).toBeInTheDocument();
  expect(screen.getAllByText(/^\d+[mhd]$/)).toHaveLength(2);
});

test("filter chip refetches with filter param", async () => {
  const calls = mockFetch({ ...ME, "/api/applications?filter=all&q=": TRACKER_LIST, "/api/applications?filter=interview&q=": EMPTY });
  renderAt("/tracker");
  await userEvent.click(await screen.findByRole("button", { name: /Interview/ }));
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/applications?filter=interview&q="]));
});

test("search is debounced and URL-encoded", async () => {
  const calls = mockFetch({ ...ME, "/api/applications?filter=all&q=": TRACKER_LIST, "/api/applications?filter=all&q=a%20b": EMPTY });
  renderAt("/tracker");
  await screen.findByText("Senior Python Engineer · Zeta");
  await userEvent.type(screen.getByLabelText("Search company or role"), "a b");
  expect(calls).not.toContainEqual(["GET", "/api/applications?filter=all&q=a"]);
  await waitFor(() => expect(calls).toContainEqual(["GET", "/api/applications?filter=all&q=a%20b"]));
  expect(calls.filter(([, p]) => p.includes("q=a"))).toHaveLength(1);
});

test("tapping a row opens the detail", async () => {
  mockFetch({ ...ME, "/api/applications?filter=all&q=": TRACKER_LIST, "/api/applications/7": DETAIL_APPLIED });
  renderAt("/tracker");
  await userEvent.click(await screen.findByText("Senior Python Engineer · Zeta"));
  expect(await screen.findByText("Timeline")).toBeInTheDocument();
});

test("detail shows labelled timeline newest first and sets interview status", async () => {
  const detail = {
    ...DETAIL_APPLIED,
    events: [
      { kind: "applied", source: "manual", detail: "", at: "2026-12-04T08:00:00Z" },
      { kind: "status_set", source: "owner", detail: "interview", at: "2026-12-04T09:00:00Z" },
    ],
  };
  const calls = mockFetch({
    ...ME,
    "/api/applications/7": detail,
    "POST /api/applications/7/status": { ...detail, status: "interview" },
    "/api/home": HOME_FIXTURE,
  });
  renderAt("/tracker/7");
  await userEvent.click(await screen.findByText("Set status"));
  const rows = screen.getByText("Timeline").nextElementSibling!.children;
  expect(rows[0]).toHaveTextContent("Status set · owner — interview");
  expect(rows[1]).toHaveTextContent("Applied · manual");
  await userEvent.click(within(screen.getByRole("menu")).getByText("Interview"));
  await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/7/status", { status: "interview" }]));
});

test("set status is hidden for non-trackable statuses", async () => {
  mockFetch({ ...ME, "/api/applications/7": { ...DETAIL_APPLIED, status: "ready" } });
  renderAt("/tracker/7");
  await screen.findByText("Timeline");
  expect(screen.queryByText("Set status")).not.toBeInTheDocument();
});

test("a failed status change shows a toast", async () => {
  mockFetch({ ...ME, "/api/applications/7": DETAIL_APPLIED, "POST /api/applications/7/status": [409, { detail: "Cannot set" }] });
  renderAt("/tracker/7");
  await userEvent.click(await screen.findByText("Set status"));
  await userEvent.click(within(screen.getByRole("menu")).getByText("Offer"));
  expect(await screen.findByRole("status")).toHaveTextContent("Cannot set");
});

test("unknown id shows not found with a link back", async () => {
  mockFetch({ ...ME });
  renderAt("/tracker/99");
  expect(await screen.findByText("Application not found")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Back to Tracker/ })).toHaveAttribute("href", "/tracker");
});
