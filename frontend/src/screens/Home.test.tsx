import { screen, waitFor, within } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import type { ApplicationCard } from "../api/types";
import { ToastHost } from "../components/ToastHost";
import { CARD_92, CARD_NEEDS_ANSWER, HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";
import Home, { pollInterval, siteTicks } from "./Home";

const home = (over: object = {}, paused = false) => ({
  ...HOME_FIXTURE,
  worker: { paused, portals: [{ ...NAUKRI_PORTAL, ...over }] },
});

describe("Home", () => {
  test("greets the owner by the name /api/home gives, never the email username", async () => {
    mockFetch({ "/api/me": { email: "jane.doe@example.com", name: "Jane Doe" }, "/api/home": { ...home(), owner_name: "Jane" } });
    renderAt("/");
    expect(await screen.findByRole("heading", { level: 2, name: /^Good (morning|afternoon|evening), Jane$/ })).toBeInTheDocument();
  });

  test("greets without a name while owner_name is empty", async () => {
    mockFetch({ "/api/me": { email: "jane.doe@example.com", name: "Jane Doe" }, "/api/home": { ...home(), owner_name: "" } });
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
    expect(await screen.findByText("Naukri needs you to sign in: tap Sign in")).toBeInTheDocument();
  });

  test("LinkedIn shows in the portal cards with its sign-in message and no Scan now button", async () => {
    const li = { ...NAUKRI_PORTAL, portal: "linkedin", health: "needs_login", applied_today: 3, daily_apply_cap: 10 };
    const data = { ...HOME_FIXTURE, worker: { paused: false, portals: [NAUKRI_PORTAL, li] }, needs_you: [] };
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": data });
    renderAt("/");
    const portals = within(await screen.findByRole("region", { name: "Automation" }));
    expect(portals.getByText("LinkedIn needs you to sign in or verify: tap Sign in")).toBeInTheDocument();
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
    await userEvent.click(within(await screen.findByRole("banner")).getByRole("button", { name: "Pause" }));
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
    await waitFor(() => expect(screen.getAllByText("Naukri needs you to sign in: tap Sign in").length).toBeGreaterThan(0), { timeout: 8000 });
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
    ["needs_login", "Naukri needs you to sign in: tap Sign in"],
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
  test("says Running with a Pause toggle while running", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home() });
    renderAt("/");
    const head = await screen.findByRole("banner");
    expect(within(head).getByText("Running")).toBeInTheDocument();
    expect(within(head).getByRole("button", { name: "Pause" })).toBeInTheDocument();
  });

  test("says Paused, and Resume posts to resume", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({}, true), "POST /api/resume": 204 });
    renderAt("/");
    const head = await screen.findByRole("banner");
    expect(within(head).getByText("Paused")).toBeInTheDocument();
    expect(within(head).queryByText("Running")).toBeNull();
    await userEvent.click(within(head).getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/resume"]));
  });
});

describe("Home today tiles", () => {
  test("show sent of matched, ready to send, replies and needs you (no daily-cap 'Left')", async () => {
    const naukri = { ...NAUKRI_PORTAL, applied_today: 4, queued: 6 };
    const wd = { ...NAUKRI_PORTAL, portal: "workday", applied_today: 1, queued: 2 };
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...HOME_FIXTURE, today: { ...HOME_FIXTURE.today, matched: 23, replies: 2 },
      worker: { paused: false, portals: [naukri, wd] }, needs_you: [CARD_NEEDS_ANSWER] } });
    renderHome();
    const tiles = await screen.findByRole("list", { name: "Today" });
    expect(within(tiles).getByText("of 23 matched")).toBeInTheDocument();
    expect(within(tiles).getByText("8")).toBeInTheDocument(); // 6 + 2 queued
    expect(within(tiles).getByText("Replies")).toBeInTheDocument();
    expect(within(tiles).getByRole("button", { name: /Needs you/ })).toBeInTheDocument();
    expect(within(tiles).queryByText("Left")).toBeNull();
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

  test("a card without questions says why and applies again, like Review", async () => {
    const card = { ...CARD_NEEDS_ANSWER, pending_questions: [], last_error: "Workday could not load the page" };
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [card] },
      "POST /api/applications/3/apply": { ...card, status: "queued" },
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(within(strip).getByText("Workday could not load the page")).toBeInTheDocument();
    expect(within(strip).queryByText("Needs answer")).toBeNull();
    expect(within(strip).queryByRole("link", { name: "Answer" })).toBeNull();
    await userEvent.click(within(strip).getByRole("button", { name: "Apply again to Senior Python Engineer" }));
    await waitFor(() => expect(calls.some((c) => c[0] === "POST" && c[1] === "/api/applications/3/apply")).toBe(true));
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

  test("a failed card can be skipped", async () => {
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...home(), needs_you: [FAILED] },
      "POST /api/applications/9/skip": { ...FAILED, status: "skipped" },
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    await userEvent.click(within(strip).getByRole("button", { name: `Skip ${FAILED.job.title}` }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/skip"]));
  });

  test("a needs-answer card can be skipped", async () => {
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...home(), needs_you: [CARD_NEEDS_ANSWER] },
      [`POST /api/applications/${CARD_NEEDS_ANSWER.id}/skip`]: { ...CARD_NEEDS_ANSWER, status: "skipped" },
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    await userEvent.click(within(strip).getByRole("button", { name: `Skip ${CARD_NEEDS_ANSWER.job.title}` }));
    await waitFor(() => expect(calls).toContainEqual(["POST", `/api/applications/${CARD_NEEDS_ANSWER.id}/skip`]));
  });

  test("Skip all failed asks first, then skips every failed job", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": { ...home(), needs_you: [FAILED, CARD_NEEDS_ANSWER], needs_counts: { failed: 14, needs_answer: 1 } },
      "POST /api/applications/skip-all": { skipped: 14 },
    });
    renderHome();
    const strip = await screen.findByRole("region", { name: "Needs you" });
    expect(within(strip).getByRole("button", { name: "Skip all that need you (1)" })).toBeInTheDocument();
    const all = within(strip).getByRole("button", { name: "Skip all failed (14)" });
    await userEvent.click(all);
    expect(calls.some(([m, p]) => m === "POST" && p === "/api/applications/skip-all")).toBe(false);
    await userEvent.click(all);
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/skip-all", { status: "failed" }]));
    expect(await screen.findByText("Skipped 14 jobs")).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledWith("Skip all 14 failed jobs? They move to Skipped and are not applied to.");
    confirm.mockRestore();
  });

  test("no Skip all buttons when nothing failed or waits", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [], needs_counts: { failed: 0, needs_answer: 0 } } });
    renderHome();
    await screen.findByRole("region", { name: "Needs you" });
    expect(screen.queryByRole("button", { name: /Skip all/ })).not.toBeInTheDocument();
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
    expect(within(strip).getByText("Needs you to sign in: tap Sign in")).toBeInTheDocument();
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
    expect(screen.queryByText("Needs you to sign in: tap Sign in")).toBeNull();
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

  test("the overview strip sums applied/cap over the apply portals", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderAt("/");
    const auto = await screen.findByRole("region", { name: "Automation" });
    expect(within(auto).getByText("Sent by JobiFy today").parentElement).toHaveTextContent("15 / 35");
    expect(within(auto).queryByText(/Need review/)).toBeNull();
  });

  test("pipeline shows four counts with percentages", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderHome();
    const pipe = await screen.findByRole("region", { name: "Pipeline" });
    expect(within(pipe).getByRole("button", { name: /Applied/ })).toHaveTextContent("5");
    expect(within(pipe).getByRole("button", { name: /Applied/ })).toHaveTextContent("45%");
    expect(within(pipe).getByRole("button", { name: /Interviewing/ })).toHaveTextContent("2");
    expect(within(pipe).getByRole("button", { name: /Offer/ })).toHaveTextContent("1");
    expect(within(pipe).getByRole("button", { name: /Rejected/ })).toHaveTextContent("3");
  });

  test.each([
    ["Applied", "applied"],
    ["Interviewing", "interview"],
    ["Offer", "offer"],
    ["Rejected", "rejected"],
  ])("tapping %s selects it, and a second tap opens the Tracker filtered", async (label, status) => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderHome();
    const pipe = await screen.findByRole("region", { name: "Pipeline" });
    const btn = within(pipe).getByRole("button", { name: new RegExp(label) });
    await userEvent.click(btn);
    expect(btn).toHaveAttribute("aria-pressed", "true");
    expect(within(pipe).getByRole("tooltip")).toHaveTextContent(label);
    expect(screen.queryByText(/^at \/tracker/)).toBeNull();
    await userEvent.click(btn);
    expect(await screen.findByText(`at /tracker?status=${status}`)).toBeInTheDocument();
  });

  test("a Home without the new fields shows zeros", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE });
    renderAt("/");
    const pipe = await screen.findByRole("region", { name: "Pipeline" });
    expect(within(pipe).getByRole("button", { name: /Applied/ })).toHaveTextContent("0");
    expect(screen.getByRole("group", { name: "New matches (7d)" }).querySelector(".m-val")).toHaveTextContent("—");
  });
});

describe("Home portal rows", () => {
  test("one status row per portal with its cap", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), worker: { paused: false, portals: [NAUKRI_PORTAL, LINKEDIN] } } });
    renderAt("/");
    const rows = await screen.findByRole("region", { name: "Automation" });
    expect(within(rows).getByText("Naukri daily cap · 12 / 25")).toBeInTheDocument();
    expect(within(rows).getByText("Workday daily cap · 3 / 10")).toBeInTheDocument();
    expect(within(rows).getAllByRole("button", { name: "Scan now" })).toHaveLength(2);
  });
});

describe("Home source card status", () => {
  test("shows today's funnel, the stuck warning, and queues all ready jobs", async () => {
    const p = {
      ready_to_queue: 4,
      funnel: { seen: 110, duplicate: 5, filtered: 105, new: 0, filtered_by: { keywords: 80, location: 20, salary: 5 } },
      stuck: "Found 300 jobs in 2 days but matched none. Check the search profile.",
    };
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(p),
      "POST /api/portals/naukri/queue-ready": { queued: 4 } });
    renderAt("/");
    const rows = within(await screen.findByRole("region", { name: "Automation" }));
    expect(rows.getByText("Today: found 110 · new 0 · filtered 105 (few keywords 80, location 20)")).toBeInTheDocument();
    expect(rows.getByRole("status")).toHaveTextContent("matched none");
    expect(rows.getByText("4 in Review it can apply itself")).toBeInTheDocument();
    await userEvent.click(rows.getByRole("button", { name: "Queue all 4 Naukri jobs" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/queue-ready"]));
  });

  test("no Queue all button when nothing is ready", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ ready_to_queue: 0 }) });
    renderAt("/");
    const rows = within(await screen.findByRole("region", { name: "Automation" }));
    await rows.findByText("Naukri daily cap · 12 / 25");
    expect(rows.queryByRole("button", { name: /Queue all/ })).toBeNull();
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

  test("a source without an apply queue has a card but no daily cap and no Scan now", async () => {
    const portals = [NAUKRI_PORTAL, src({ portal: "careers" })];
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals } } });
    renderAt("/");
    const list = await screen.findByRole("region", { name: "Automation" });
    const card = within(list).getByRole("article", { name: "Company careers" });
    expect(within(card).queryByRole("button", { name: /Scan now|Scanning/ })).toBeNull();
    expect(within(card).queryByText(/daily cap/)).toBeNull();
    expect(within(list).getAllByRole("button", { name: /Scan now|Scanning/ })).toHaveLength(1);
    expect(within(list).getAllByText(/daily cap/)).toHaveLength(1);
  });
});

describe("Home dashboard", () => {
  const metrics = { total_applied: 40, matches_7d: 15, replies_7d: 3, interviews: 2, applied_7d: 6, interviews_7d: 1, prev: { matches_7d: 10, replies_7d: 4, applied_7d: 5, interviews_7d: 0 } };
  const series = { applied: Array(14).fill(1), matches: Array(14).fill(2), replies: Array(14).fill(0), interviews: Array(14).fill(0) };
  const full = { ...HOME_FIXTURE, metrics, series, last_synced_at: new Date(Date.now() - 5 * 60000).toISOString(), today: { ...HOME_FIXTURE.today, scanned: 120, matched: 9 } };

  test("metric cards show the change arrow and percentage, and + this week for total applications", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderAt("/");
    const card = (name: string) => within(screen.getByRole("group", { name }));
    await screen.findByRole("group", { name: "Total applications" });
    expect(card("Total applications").getByText("40")).toBeInTheDocument();
    expect(card("Total applications").getByText("+6 this week")).toBeInTheDocument();
    expect(card("New matches (7d)").getByText("▲ 50%")).toBeInTheDocument();
    expect(card("Recruiter replies (7d)").getByText("▼ 25%")).toBeInTheDocument();
    expect(card("Interviews").getByText("2")).toBeInTheDocument();
    expect(card("Interviews").getByText("—")).toBeInTheDocument(); // previous period had none: no percentage to show
  });

  test("a metric with no data shows a dash, never a made-up number", async () => {
    const nulls = { ...metrics, matches_7d: null, replies_7d: null };
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...full, metrics: nulls } });
    renderAt("/");
    await screen.findByRole("group", { name: "Total applications" });
    expect(within(screen.getByRole("group", { name: "New matches (7d)" })).getAllByText("—")).toHaveLength(2); // value and change
    expect(screen.getByRole("group", { name: "Recruiter replies (7d)" }).querySelector(".m-val")).toHaveTextContent(/^—$/);
  });

  test("each metric card carries a sparkline with a table behind it", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    renderAt("/");
    const g = await screen.findByRole("group", { name: "Total applications" });
    expect(within(g).getByRole("img", { name: /last 14 days/ })).toBeInTheDocument();
    expect(within(g).getAllByRole("row")).toHaveLength(15);
  });

  test("the overview shows scan counts, or dashes before the first scan log", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full });
    const { unmount } = renderAt("/");
    const auto = await screen.findByRole("region", { name: "Automation" });
    expect(within(auto).getByText("Scanned today").parentElement).toHaveTextContent("120");
    expect(within(auto).getByText("Matched today").parentElement).toHaveTextContent("9");
    expect(within(auto).getByText("Last successful scan").parentElement).toHaveTextContent("5m ago");
    unmount();
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...full, last_synced_at: null, today: { ...full.today, scanned: null, matched: null } } });
    renderAt("/");
    const again = await screen.findByRole("region", { name: "Automation" });
    expect(within(again).getByText("Scanned today").parentElement).toHaveTextContent("—");
    expect(within(again).getByText("Last successful scan").parentElement).toHaveTextContent("—");
  });

  test("a source's Pause posts to its route and the card shows Paused", async () => {
    let paused = false;
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      get "/api/home"() { return home({ paused }); },
      get "POST /api/portals/naukri/pause"() { paused = true; return 204; },
    });
    renderAt("/");
    const card = within(await screen.findByRole("article", { name: "Naukri" }));
    expect(card.getByText("Online")).toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: "Pause Naukri" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/pause"]));
    expect(await card.findByText("Paused")).toBeInTheDocument();
    expect(card.getByRole("button", { name: "Resume Naukri" })).toBeInTheDocument();
    expect(calls).not.toContainEqual(["POST", "/api/pause"]);
  });

  test("a paused source's Resume posts to its resume route", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home({ paused: true }), "POST /api/portals/naukri/resume": 204 });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Resume Naukri" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/resume"]));
  });

  test("a source stopped after failures in a row offers Resume, which posts to its resume route", async () => {
    const stopped = { health: "error", last_error: "Stopped after 3 failures in a row: A button couldn't be clicked" };
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(stopped), "POST /api/portals/naukri/resume": 204 });
    renderAt("/");
    const card = within(await screen.findByRole("article", { name: "Naukri" }));
    expect(card.queryByRole("button", { name: "Pause Naukri" })).not.toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: "Resume Naukri" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/portals/naukri/resume"]));
  });

  test("the activity feed shows the server's text and links an application's event to its job", async () => {
    const items = [
      { id: "e5", at: new Date(Date.now() - 2 * 60000).toISOString(), kind: "applied", text: "Applied to Platform Engineer at Orbit", app_id: 9, portal: "naukri" },
      { id: "s2", at: new Date(Date.now() - 30 * 60000).toISOString(), kind: "scan", text: "Naukri scan: 12 new matches", portal: "naukri" },
    ];
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full, "/api/activity?limit=30": items });
    renderHome();
    const feed = await screen.findByRole("list", { name: "Recent activity" });
    expect(within(feed).getByRole("link", { name: /Applied to Platform Engineer at Orbit/ })).toHaveAttribute("href", "/job/9");
    expect(within(feed).getByText("Naukri scan: 12 new matches")).toBeInTheDocument();
    expect(within(feed).getAllByRole("link")).toHaveLength(1);
  });

  test("Live activity collapses and expands, and the choice is remembered", async () => {
    localStorage.removeItem("home.activity");
    const items = [{ id: "e5", at: new Date().toISOString(), kind: "applied", text: "Applied to X at Y", app_id: 9, portal: "naukri" }];
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full, "/api/activity?limit=30": items });
    renderHome();
    await screen.findByRole("list", { name: "Recent activity" });
    const toggle = screen.getByRole("button", { name: "Live activity" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("list", { name: "Recent activity" })).not.toBeInTheDocument();
    expect(localStorage.getItem("home.activity")).toBe("closed");
    await userEvent.click(toggle);
    expect(await screen.findByRole("list", { name: "Recent activity" })).toBeInTheDocument();
    localStorage.removeItem("home.activity");
  });

  test("the overview strip shows mails sent today", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...full, today: { ...full.today, mails_sent: 3 } }, "/api/activity?limit=30": [] });
    renderHome();
    const term = await screen.findByText("Mails sent today");
    expect(term.parentElement).toHaveTextContent("3");
  });

  test("with no activity the feed shows an empty state", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": full, "/api/activity?limit=30": [] });
    renderAt("/");
    expect(await screen.findByText("No activity yet")).toBeInTheDocument();
  });

  test("recommended jobs: the top 3 ready matches by score, Apply following applyKind", async () => {
    const mk = (id: number, score: number, over: object = {}) => ({ ...CARD_92, id, score, job: { ...CARD_92.job, title: `Job ${id}`, ...over } });
    const ready = [mk(1, 50), mk(2, 95), mk(3, 70, { external_kind: "other", external_url: "https://kite.example/x" }), mk(4, 80), mk(5, 10)];
    const calls = mockFetch({
      "/api/me": { email: "a@b.c" },
      "/api/home": full,
      "/api/review": { ready, needs_answer: [], skipped: [] },
      "POST /api/applications/2/apply": { ...ready[1], status: "queued" },
    });
    renderHome();
    const rec = within(await screen.findByRole("region", { name: "Recommended jobs" }));
    const titles = (await rec.findAllByRole("article")).map((a) => a.getAttribute("aria-label"));
    expect(titles).toEqual(["Job 2", "Job 4", "Job 3"]);
    expect(rec.getAllByRole("button", { name: "Apply" })).toHaveLength(2); // native ones; the company-site job gets no Apply
    expect(within(rec.getByRole("article", { name: "Job 3" })).queryByRole("button", { name: "Apply" })).toBeNull();
    expect(within(rec.getByRole("article", { name: "Job 3" })).getByRole("link", { name: "Company site" })).toHaveAttribute("href", "https://kite.example/x");
    expect(rec.getAllByRole("link", { name: "View details" })[0]).toHaveAttribute("href", "/job/2");
    expect(rec.getByRole("img", { name: "Match 95%" })).toBeInTheDocument();
    await userEvent.click(within(rec.getByRole("article", { name: "Job 2" })).getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/2/apply"]));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
  });

  test("the bell opens a list of what needs you; an entry opens that job", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...full, needs_you: [CARD_NEEDS_ANSWER, CARD_92] } });
    renderAt("/");
    const bell = await screen.findByRole("button", { name: "2 need you" });
    await userEvent.click(bell);
    const menu = screen.getByRole("menu", { name: "Needs you" });
    const items = within(menu).getAllByRole("menuitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveAttribute("href", `/job/${CARD_NEEDS_ANSWER.id}`);
    expect(items[0]).toHaveTextContent(CARD_NEEDS_ANSWER.job.title);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    await userEvent.click(bell);
    await userEvent.click(within(screen.getByRole("menu")).getAllByRole("menuitem")[0]);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  test("jobs the owner marked as applied count in the headline, not toward the caps", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...full, worker: { paused: false, portals: [
      { ...NAUKRI_PORTAL, applied_by_owner: 1 }, { ...NAUKRI_PORTAL, portal: "indeed", applied_today: 0, applied_by_owner: 1, last_new: 3, funnel: null }] } } });
    renderAt("/");
    expect(await screen.findByText(`${NAUKRI_PORTAL.applied_today + 2} sent today.`)).toBeInTheDocument();
    expect(screen.getByText(`${NAUKRI_PORTAL.applied_today + 1}/${NAUKRI_PORTAL.daily_apply_cap}`)).toBeInTheDocument();
    expect(screen.getByText("3 new today · 1 applied")).toBeInTheDocument();
    expect((await screen.findByText("Sent by JobiFy today")).previousSibling).toHaveTextContent(new RegExp(`^${NAUKRI_PORTAL.applied_today} /`));
  });

  test("the header shows today's headline, the scanning state and when it last synced", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...full, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, scanning: true }] } } });
    renderAt("/");
    const head = await screen.findByRole("banner");
    expect(within(head).getByText(`${NAUKRI_PORTAL.applied_today} sent today.`)).toBeInTheDocument();
    expect(within(head).getByText("Scanning")).toBeInTheDocument();
    expect(within(head).getByText("Last synced 5m ago")).toBeInTheDocument();
  });
});

describe("Emails about your applications", () => {
  const SIGNAL = { id: 5, application_id: 9, company: "Expedia Group", title: "Data Scientist II", status: "applied",
    kind: "rejection", subject: "Your application", evidence: "We've decided to move forward with other candidates",
    mark_as: "rejected", received_at: "2026-12-16T09:00:00Z" };

  test("shows the email's own words and marks the tracker only on a tap", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "/api/inbox/signals": [SIGNAL],
      "POST /api/inbox/signals/5/accept": { status: "rejected" } });
    renderAt("/");
    expect(await screen.findByText("Rejection?")).toBeInTheDocument();
    expect(screen.getByText("“We've decided to move forward with other candidates”")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mark rejected" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/inbox/signals/5/accept"]));
  });

  test("Not right dismisses it; no emails, no section", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "/api/inbox/signals": [SIGNAL],
      "POST /api/inbox/signals/5/dismiss": 204 });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Not right" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/inbox/signals/5/dismiss"]));
  });

  const OUTREACH = { id: 7, application_id: null, company: "Medlify", title: "Senior ML Engineer", status: null,
    kind: "outreach", subject: "Job Opportunity", evidence: "We are hiring a Senior ML Engineer at Medlify",
    mark_as: null, sender: "Asha Rao", received_at: "2026-12-18T05:55:00Z" };

  test("a recruiter's outreach can be added to the Tracker", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "/api/inbox/signals": [OUTREACH],
      "POST /api/inbox/signals/7/track": { application_id: 42 } });
    renderAt("/");
    const section = await screen.findByRole("region", { name: "Emails about your jobs" });
    expect(within(section).getByText("Recruiter reached out")).toBeInTheDocument();
    expect(within(section).getByText("Medlify · from Asha Rao")).toBeInTheDocument();
    await userEvent.click(within(section).getByRole("button", { name: "Add to Tracker" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/inbox/signals/7/track"]));
    expect(await screen.findByText("Added to Tracker: their next emails are matched to it")).toBeInTheDocument();
  });

  test("a recruiter's outreach can be dismissed", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "/api/inbox/signals": [OUTREACH],
      "POST /api/inbox/signals/7/ignore": 204 });
    renderAt("/");
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/inbox/signals/7/ignore"]));
  });
});

describe("Home dispatch board", () => {
  test("one mark per application today: sent, failed, waiting for you, then the empty slots to the cap", () => {
    const now = new Date().toISOString();
    const old = new Date(Date.now() - 3 * 86_400_000).toISOString();
    const p = { ...NAUKRI_PORTAL, applied_today: 3, daily_apply_cap: 8 };
    const cards = [
      { ...FAILED, updated_at: now, job: { ...FAILED.job, portal: "naukri" } },
      { ...CARD_NEEDS_ANSWER, updated_at: now, job: { ...CARD_NEEDS_ANSWER.job, portal: "naukri" } },
      { ...FAILED, id: 99, updated_at: old, job: { ...FAILED.job, portal: "naukri" } }, // not today
      { ...FAILED, id: 98, updated_at: now, job: { ...FAILED.job, portal: "workday" } }, // another site
    ];
    expect(siteTicks(p, cards)).toEqual(["go", "go", "go", "stop", "sig", "empty", "empty", "empty"]);
    expect(siteTicks({ ...p, applied_today: 9 }, [])).toHaveLength(9); // past the cap the run grows
  });

  test("the board has a line per site that says what it did today", async () => {
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": { ...home(), needs_you: [] } });
    renderAt("/");
    const board = await screen.findByRole("region", { name: `${NAUKRI_PORTAL.applied_today} sent today. Nothing needs you.` });
    expect(within(board).getByText(`Naukri: ${NAUKRI_PORTAL.applied_today} sent, cap ${NAUKRI_PORTAL.daily_apply_cap} a day.`)).toBeInTheDocument();
  });
});

describe("Messages from recruiters", () => {
  const MSG = { id: 3, portal: "instahyre", application_id: 9, company: "Acme Games", job_title: "Data Scientist",
    sender: "Riya Recruiter", subject: "Interested?", text: "Please complete a questionnaire.",
    links: [{ text: "Click here to open questionnaire", url: "https://www.instahyre.com/questionnaire/1/2" }],
    url: "https://www.instahyre.com/candidate/inbox/4242/9000001/", state: "new", sent_at: "2026-12-18T18:08:28Z" };

  test("shows the message with its links, and Done hides it", async () => {
    const calls = mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "/api/messages": [MSG],
      "POST /api/messages/3/done": 204 });
    renderAt("/");
    const section = await screen.findByRole("region", { name: "Messages from recruiters" });
    expect(within(section).getByText("Questionnaire")).toBeInTheDocument();
    expect(within(section).getByText("“Please complete a questionnaire.”")).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "Open questionnaire" })).toHaveAttribute("href", MSG.links[0].url);
    expect(within(section).getByRole("link", { name: "Open on Instahyre" })).toHaveAttribute("href", MSG.url);
    await userEvent.click(within(section).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/messages/3/done"]));
  });

  test("a Naukri recruiter email shows its form and opens the email", async () => {
    const mail = { ...MSG, id: 4, portal: "naukri", links: [{ text: "Open form", url: "https://forms.cloud.microsoft/r/AbC" }],
      url: "https://mail.google.com/mail/u/0/#all/m1", text: "Please complete the form linked below." };
    mockFetch({ "/api/me": { email: "a@b.c" }, "/api/home": home(), "/api/messages": [mail] });
    renderAt("/");
    const section = await screen.findByRole("region", { name: "Messages from recruiters" });
    expect(within(section).getByText("Form to fill")).toBeInTheDocument();
    expect(within(section).getByText(/Acme Games · Naukri/)).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "Open form" })).toHaveAttribute("href", mail.links[0].url);
    expect(within(section).getByRole("link", { name: "Open email" })).toHaveAttribute("href", mail.url);
  });
});
