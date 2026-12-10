import { screen, waitFor, within } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import type { ApplicationCard } from "../api/types";
import { ToastHost } from "../components/ToastHost";
import { CARD_92, CARD_NEEDS_ANSWER, HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";
import Home, { pollInterval } from "./Home";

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

  test("LinkedIn shows in the portal cards with its sign-in message and no Scan now button", async () => {
    const li = { ...NAUKRI_PORTAL, portal: "linkedin", health: "needs_login", applied_today: 3, daily_apply_cap: 10 };
    const data = { ...HOME_FIXTURE, worker: { paused: false, portals: [NAUKRI_PORTAL, li] }, needs_you: [] };
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": data });
    renderAt("/");
    const portals = within(await screen.findByRole("region", { name: "Portals" }));
    expect(portals.getByText("LinkedIn needs you to sign in or verify \u2014 open the app's LinkedIn window")).toBeInTheDocument();
    expect(portals.getByText("LinkedIn daily cap · 3 / 10")).toBeInTheDocument();
    expect(portals.getAllByRole("button", { name: "Scan now" })).toHaveLength(1); // Naukri only: Apify scans are scheduled
  });

  test("shows applied/cap, cap and pending scan", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ next_scan_at: null }) });
    renderAt("/");
    expect(await screen.findByText("12 / 25")).toBeInTheDocument();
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

const FAILED: ApplicationCard = {
  ...CARD_92,
  id: 9,
  status: "failed",
  last_error: "Apply button not found",
  job: { ...CARD_92.job, title: "Platform Engineer", company: "Orbit" },
};
const FAILED_EXTERNAL: ApplicationCard = {
  ...FAILED,
  id: 10,
  job: { ...FAILED.job, title: "SRE", company: "Kite Labs", external_kind: "other", external_url: "https://kite.example/sre" },
};
const LINKEDIN = { ...NAUKRI_PORTAL, portal: "workday", applied_today: 3, daily_apply_cap: 10 };

/** Shows where a tap went, so navigation from Home can be checked. */
function Where() {
  const loc = useLocation();
  return <p>at {loc.pathname}{loc.search}</p>;
}
const renderHome = () =>
  renderAt(
    "/",
    <ToastHost>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </ToastHost>,
  );

describe("Home header", () => {
  test("says Connected with a Pause toggle while running", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home() });
    renderAt("/");
    const head = await screen.findByRole("banner");
    expect(within(head).getByText("Connected")).toBeInTheDocument();
    expect(within(head).getByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  test("says Paused, and Resume posts to resume", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({}, true), "POST /api/resume": 204 });
    renderAt("/");
    const head = await screen.findByRole("banner");
    expect(within(head).getByText("Paused")).toBeInTheDocument();
    expect(within(head).queryByText("Connected")).toBeNull();
    await userEvent.click(within(head).getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/resume"]));
  });
});

describe("Home Needs you", () => {
  test("a needs-answer card links to the job's details to answer", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [CARD_NEEDS_ANSWER] } });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(within(strip).getByText("Senior Python Engineer")).toBeInTheDocument();
    expect(within(strip).getByText("Zeta")).toBeInTheDocument();
    expect(within(strip).getByText("2 questions")).toBeInTheDocument();
    await userEvent.click(within(strip).getByRole("link", { name: "Answer" }));
    expect(await screen.findByText("at /job/3")).toBeInTheDocument();
  });

  test("a failed card retries the apply and says it is queued", async () => {
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...home(), needs_you: [FAILED] },
      "POST /api/applications/9/apply": { ...FAILED, status: "queued" },
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(within(strip).getByText("Apply button not found")).toBeInTheDocument();
    await userEvent.click(within(strip).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/apply"]));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
  });

  test("after Retry the home query is refetched and the card leaves Needs you", async () => {
    let retried = false;
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      get "/api/home"() { return { ...home(), needs_you: retried ? [] : [FAILED] }; },
      get "POST /api/applications/9/apply"() { retried = true; return { ...FAILED, status: "queued" }; },
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    const before = calls.filter((c) => c[1] === "/api/home").length;
    await userEvent.click(within(strip).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByText("Platform Engineer")).toBeNull());
    expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(before);
    expect(screen.getByText("All caught up")).toBeInTheDocument();
  });

  test("Retry is disabled while its request is pending", async () => {
    mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...home(), needs_you: [FAILED] },
      "POST /api/applications/9/apply": { ...FAILED, status: "queued" },
    });
    const inner = globalThis.fetch;
    let release = () => {};
    const gate = new Promise<void>((r) => { release = r; });
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "POST") await gate;
      return inner(input, init);
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    const btn = within(strip).getByRole("button", { name: "Retry" });
    await userEvent.click(btn);
    await waitFor(() => expect(btn).toBeDisabled());
    release();
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
  });

  test("a failed card that cannot be retried here opens the job instead", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [FAILED_EXTERNAL] } });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(within(strip).queryByRole("button", { name: "Retry" })).toBeNull();
    await userEvent.click(within(strip).getByRole("link", { name: "Open" }));
    expect(await screen.findByText("at /job/10")).toBeInTheDocument();
  });

  test("a CAPTCHA or email-verification failure opens the posting instead of Retry", async () => {
    const workday = { ...FAILED.job, external_kind: "workday", external_url: "https://db.wd3.myworkdayjobs.com/job/1" };
    const captcha = { ...FAILED, last_error: "CAPTCHA on Deutsche Bank \u2014 apply manually", job: workday };
    const verify = { ...FAILED, id: 11, last_error: "Verify your email for Deutsche Bank: no Workday email within 3 min", job: { ...workday, title: "SRE" } };
    const other = { ...FAILED, id: 12, job: { ...FAILED.job, title: "Data Engineer" } };
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [captcha, verify, other] } });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    const cardOf = (title: string) => within(strip).getByText(title).closest(".need") as HTMLElement;
    for (const title of [captcha.job.title, "SRE"]) {
      expect(within(cardOf(title)).queryByRole("button", { name: "Retry" })).toBeNull();
      const open = within(cardOf(title)).getByRole("link", { name: "Open" });
      expect(open).toHaveAttribute("href", workday.external_url);
      expect(open).toHaveAttribute("target", "_blank");
    }
    expect(within(cardOf("Data Engineer")).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  test("Retry refreshes the job's details too", async () => {
    const spy = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    try {
      mockFetch({
        "/api/me": { email: "a@b.c" },
        "/api/home": { ...home(), needs_you: [FAILED] },
        "POST /api/applications/9/apply": { ...FAILED, status: "queued" },
      });
      renderHome();
      const strip = await screen.findByRole("region", { name: "Needs you" });
      await userEvent.click(within(strip).getByRole("button", { name: "Retry" }));
      await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["application", "9"] }));
    } finally {
      spy.mockRestore();
    }
  });

  test("a portal that needs a login gets a card whose action tells the worker it is back", async () => {
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...home({ health: "needs_login" }), needs_you: [] },
      "POST /api/portals/naukri/login-ok": 204,
    });
    renderAt("/");
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(within(strip).getByText("Log in on the Mac")).toBeInTheDocument();
    expect(within(strip).getByText("Naukri")).toBeInTheDocument();
    expect(screen.queryByText("All caught up")).toBeNull();
    await userEvent.click(within(strip).getByRole("button", { name: "I've logged in again" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/login-ok"]));
    await waitFor(() => expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(1));
  });

  test("healthy portals get no login card", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home() });
    renderAt("/");
    await screen.findByRole("region", { name: "Needs you" });
    expect(screen.queryByText("Log in on the Mac")).toBeNull();
    expect(screen.queryByRole("button", { name: "I've logged in again" })).toBeNull();
  });
});

describe("Home today and pipeline", () => {
  const full = {
    ...HOME_FIXTURE,
    today: { ...HOME_FIXTURE.today, new_matches: 7 },
    worker: { paused: false, portals: [NAUKRI_PORTAL, LINKEDIN] },
    pipeline: { applied: 5, interview: 2, offer: 1, rejected: 3 },
    replies_7d: 4,
  };

  test("today tiles: applied/cap summed over portals, new matches, replies in 7 days", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderAt("/");
    const today = await screen.findByRole("region", { name: "Today" });
    expect(within(today).getByText("Applied today").parentElement).toHaveTextContent("15 / 35");
    expect(within(today).getByText("New matches").parentElement).toHaveTextContent("7");
    expect(within(today).getByText("Replies (7d)").parentElement).toHaveTextContent("4");
  });

  test("a Mails sent tile shows today's mails, after Replies", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderAt("/");
    const today = await screen.findByRole("region", { name: "Today" });
    expect(within(today).getByText("Mails sent").parentElement).toHaveTextContent("5");
    const labels = Array.from(today.querySelectorAll(".tile span")).map((e) => e.textContent);
    expect(labels).toEqual(["Applied today", "New matches", "Replies (7d)", "Mails sent"]);
    expect(within(today).queryByText(/Need review/)).toBeNull();
  });

  test("pipeline shows four counts", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderHome();
    const pipe = await screen.findByRole("region", { name: "Pipeline" });
    expect(within(pipe).getByRole("link", { name: /Applied/ })).toHaveTextContent("5");
    expect(within(pipe).getByRole("link", { name: /Interviewing/ })).toHaveTextContent("2");
    expect(within(pipe).getByRole("link", { name: /Offer/ })).toHaveTextContent("1");
    expect(within(pipe).getByRole("link", { name: /Rejected/ })).toHaveTextContent("3");
  });

  test.each([
    ["Applied", "applied"],
    ["Interviewing", "interview"],
    ["Offer", "offer"],
    ["Rejected", "rejected"],
  ])("tapping %s opens the Tracker filtered", async (label, status) => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderHome();
    const pipe = await screen.findByRole("region", { name: "Pipeline" });
    await userEvent.click(within(pipe).getByRole("link", { name: new RegExp(label) }));
    expect(await screen.findByText(`at /tracker?status=${status}`)).toBeInTheDocument();
  });

  test("a Home without the new fields shows zeros", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE });
    renderAt("/");
    const today = await screen.findByRole("region", { name: "Today" });
    expect(within(today).getByText("New matches").parentElement).toHaveTextContent("0");
    const pipe = screen.getByRole("region", { name: "Pipeline" });
    expect(within(pipe).getByRole("link", { name: /Applied/ })).toHaveTextContent("0");
  });
});

describe("Home portal rows", () => {
  test("one status row per portal with its cap", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), worker: { paused: false, portals: [NAUKRI_PORTAL, LINKEDIN] } } });
    renderAt("/");
    const rows = await screen.findByRole("region", { name: "Portals" });
    expect(within(rows).getByText("Naukri daily cap · 12 / 25")).toBeInTheDocument();
    expect(within(rows).getByText("Workday daily cap · 3 / 10")).toBeInTheDocument();
    expect(within(rows).getAllByRole("button", { name: "Scan now" })).toHaveLength(2);
  });
});

describe("Home Apify sources", () => {
  const src = (over: object = {}) => ({ ...NAUKRI_PORTAL, portal: "linkedin", ...over });

  test("Needs you lists a source that needs its Apify token", async () => {
    const portals = [NAUKRI_PORTAL, src({ health: "needs_token", last_error: "Apify token missing or invalid" })];
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...HOME_FIXTURE, needs_you: [], worker: { paused: false, portals } } });
    renderAt("/");
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(await within(strip).findByText("LinkedIn — Apify token missing or invalid")).toBeInTheDocument();
    expect(within(strip).getByRole("link", { name: "Add token" })).toHaveAttribute("href", "/profile");
    expect(within(strip).queryByText("All caught up")).toBeNull();
  });

  test("sources are not in the Portals list or the daily cap", async () => {
    const portals = [NAUKRI_PORTAL, src()];
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals } } });
    renderAt("/");
    const list = await screen.findByRole("region", { name: "Portals" });
    expect(within(list).getAllByRole("button", { name: /Scan now|Scanning/ })).toHaveLength(1);
  });
});
