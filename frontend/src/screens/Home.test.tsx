import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const home = (over: object = {}, paused = false) => ({
  ...HOME_FIXTURE,
  worker: { paused, portals: [{ ...NAUKRI_PORTAL, ...over }] },
});

describe("Home", () => {
  test("shows needs_login warning", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ health: "needs_login" }) });
    renderAt("/");
    expect(await screen.findByText("Log in to Naukri on the Mac")).toBeInTheDocument();
  });

  test("shows hero, cap and pending scan", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ next_scan_at: null }) });
    renderAt("/");
    expect(await screen.findByText("12 applied")).toBeInTheDocument();
    expect(screen.getByText(/next scan pending/)).toBeInTheDocument();
    expect(screen.getByText("Naukri daily cap · 12 / 25")).toBeInTheDocument();
    expect(screen.getByText("Online")).toBeInTheDocument();
  });

  test("next scan minutes round up with a minimum of 1", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ next_scan_at: new Date(Date.now() + 1000).toISOString() }) });
    renderAt("/");
    expect(await screen.findByText(/next scan in 1 min/)).toBeInTheDocument();
  });

  test("pause posts and refetches home", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "POST /api/pause": 204 });
    renderAt("/");
    await userEvent.click(await screen.findByText("Pause"));
    await waitFor(() => expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(1));
    expect(calls).toContainEqual(["POST", "/api/pause"]);
  });

  test("resume shown when paused", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({}, true) });
    renderAt("/");
    expect(await screen.findByText("Resume")).toBeInTheDocument();
  });

  test.each([
    [409, "Paused — resume first"],
    [503, "Scanner is off"],
  ])("scan now %i toasts", async (status, text) => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "POST /api/portals/naukri/scan": [status, { detail: "x" }] });
    renderAt("/");
    await userEvent.click(await screen.findByText("Scan now"));
    expect(await screen.findByText(text)).toBeInTheDocument();
  });

  test("an overdue scan says so instead of a clamped minute", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ next_scan_at: new Date(Date.now() - 30 * 60000).toISOString() }) });
    renderAt("/");
    expect(await screen.findByText(/scan overdue/)).toBeInTheDocument();
    expect(screen.queryByText(/next scan in/)).not.toBeInTheDocument();
  });

  test("shows when the last scan ran", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ last_scan_at: new Date(Date.now() - 20 * 60000).toISOString() }) });
    renderAt("/");
    expect(await screen.findByText("Last scan 20m ago")).toBeInTheDocument();
  });

  test("shows that no scan has run yet", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ last_scan_at: null }) });
    renderAt("/");
    expect(await screen.findByText("No scan yet")).toBeInTheDocument();
  });

  test("scan shows scanning then new-match toast", async () => {
    let scanning = true;
    mockFetch({ "/api/me": { email: "a@b.c" }, get "/api/home"() { return home({ scanning, last_new: 4 }); } });
    renderAt("/");
    expect(await screen.findByText("Scanning…")).toBeDisabled();
    scanning = false;
    expect(await screen.findByText("4 new matches", {}, { timeout: 5000 })).toBeInTheDocument();
  }, 10000);

  test("shows why the queue is waiting", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ queued: 3, queue_wait: "next in 2 min" }) });
    renderAt("/");
    expect(await screen.findByText(/3 queued · next in 2 min/)).toBeInTheDocument();
  });

  test.each([
    ["running", "Already scanning"],
    ["paused", "Paused"],
    ["inactive", "Outside active hours"],
    ["needs_login", "Log in to Naukri on the Mac"],
  ])("scan not started toasts reason %s", async (reason, text) => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ health: "ok" }), "POST /api/portals/naukri/scan": [202, { started: false, reason }] });
    renderAt("/");
    await userEvent.click(await screen.findByText("Scan now"));
    expect(await screen.findByText(text)).toBeInTheDocument();
  });
});
