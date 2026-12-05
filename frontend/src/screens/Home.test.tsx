import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";
import { pollInterval } from "./Home";

const home = (over: object = {}, paused = false) => ({
  ...HOME_FIXTURE,
  worker: { paused, portals: [{ ...NAUKRI_PORTAL, ...over }] },
});

describe("Home", () => {
  test("greets the owner by the name from the answer bank, never the email username", async () => {
    mockFetch({ "/api/me": { email: "owner@example.com", name: "Asha Rao" }, "/api/home": home() });
    renderAt("/");
    expect(await screen.findByRole("heading", { level: 2, name: /^Good (morning|afternoon|evening), Asha Rao$/ })).toBeInTheDocument();
  });

  test("greets without a name while the answer bank has none", async () => {
    mockFetch({ "/api/me": { email: "owner@example.com", name: "" }, "/api/home": home() });
    renderAt("/");
    expect(await screen.findByRole("heading", { level: 2, name: /^Good (morning|afternoon|evening)$/ })).toBeInTheDocument();
  });

  test("an empty Needs you list says all caught up", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [] } });
    renderAt("/");
    expect(await screen.findByText("All caught up")).toBeInTheDocument();
  });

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
    let n = 0;
    const seq = () => {
      n += 1;
      if (n <= 2) return home({ scanning: false }); // initial load and the post-scan refetch miss it
      if (n <= 4) return home({ scanning: true });
      return home({ scanning: false, last_new: 4, last_scan_at: new Date().toISOString() });
    };
    mockFetch({
      "/api/me": { email: "a@b.c" },
      get "/api/home"() { return seq(); },
      "POST /api/portals/naukri/scan": [202, { started: true, reason: "started" }],
    });
    renderAt("/");
    await userEvent.click(await screen.findByText("Scan now"));
    expect(await screen.findByText("Scanning…")).toBeDisabled();
    await new Promise((r) => setTimeout(r, 3500));
    expect(screen.getByText("Scanning…")).toBeDisabled();
    expect(await screen.findByText("4 new matches", {}, { timeout: 8000 })).toBeInTheDocument();
  }, 20000);

  test("no new-matches toast when the scan left the portal unhealthy", async () => {
    let n = 0;
    mockFetch({
      "/api/me": { email: "a@b.c" },
      get "/api/home"() { n += 1; return n <= 1 ? home() : n <= 3 ? home({ scanning: true }) : home({ scanning: false, health: "needs_login" }); },
      "POST /api/portals/naukri/scan": [202, { started: true, reason: "started" }],
    });
    renderAt("/");
    await userEvent.click(await screen.findByText("Scan now"));
    await waitFor(() => expect(screen.getAllByText("Log in to Naukri on the Mac").length).toBeGreaterThan(0), { timeout: 8000 });
    expect(screen.queryByText(/new matches/)).toBeNull();
  }, 20000);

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

describe("Home stopped portal and polling", () => {
  test("a portal stopped by the circuit breaker shows why", async () => {
    const msg = "Stopped after 3 failures in a row: Unexpected error: boom";
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ health: "error", last_error: msg, queued: 2, queue_wait: msg }) });
    renderAt("/");
    expect(await screen.findByText(msg)).toBeInTheDocument();
  });

  test("polls fast only while something runs", () => {
    const p = { ...NAUKRI_PORTAL, scanning: false, applying: false, queued: 0, queue_wait: null };
    expect(pollInterval([p], true)).toBe(3_000);
    expect(pollInterval([{ ...p, scanning: true }], false)).toBe(3_000);
    expect(pollInterval([{ ...p, applying: true }], false)).toBe(3_000);
    expect(pollInterval([{ ...p, queued: 2 }], false)).toBe(15_000);
    expect(pollInterval([{ ...p, queued: 2, queue_wait: "Outside active hours" }], false)).toBe(60_000);
    expect(pollInterval([p], false)).toBe(60_000);
  });
});
