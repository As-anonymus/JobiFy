import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useParams } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import type { ApplicationCard } from "../api/types";
import { ToastHost } from "../components/ToastHost";
import { CARD_60, CARD_92, CARD_NEEDS_ANSWER, HOME_FIXTURE, NAUKRI_PORTAL, NEW_PROFILE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";
import Review from "./Review";

const base = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };
const rv = (ready: ApplicationCard[] = [], needs_answer: ApplicationCard[] = [], skipped: ApplicationCard[] = []) => ({ ready, needs_answer, skipped });
const ago = (hours: number) => new Date(Date.now() - hours * 3600_000).toISOString();

/** The card for a job title. */
const card = async (title: string) => screen.findByRole("article", { name: title });

/** Opens a card's ⋯ menu and returns the sheet. */
async function openMenu(title: string) {
  await userEvent.click(within(await card(title)).getByRole("button", { name: "More actions" }));
  return screen.getByRole("dialog");
}

/** Opens the filter sheet; returns it. */
async function openFilters() {
  await userEvent.click(screen.getByRole("button", { name: /^Filters/ }));
  return screen.findByRole("dialog", { name: "Filters" });
}
const grp = (sheet: HTMLElement, name: string) => within(sheet).getByRole("group", { name });

const segment = (name: string) => screen.getByRole("button", { name });

/** Switches to Needs answer and opens a card's answer stepper; returns the sheet. */
async function openStepper(title: string) {
  await userEvent.click(await screen.findByRole("button", { name: /^Needs answer/ }));
  await userEvent.click(within(await card(title)).getByRole("button", { name: "Answer questions" }));
  return screen.findByRole("dialog", { name: "Answer questions" });
}

describe("Review", () => {
  test("filters by search text", async () => {
    mockFetch({ ...base, "/api/review": rv([CARD_92, CARD_60]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    const search = screen.getByRole("searchbox", { name: "Search jobs" });
    await userEvent.type(search, "ZETA");
    expect(screen.getByRole("article", { name: CARD_92.job.title })).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: CARD_60.job.title })).toBeNull();
    await userEvent.clear(search);
    await userEvent.type(search, "fastapi"); // a skill only CARD_92 matched
    expect(screen.getByRole("article", { name: CARD_92.job.title })).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: CARD_60.job.title })).toBeNull();
    await userEvent.clear(search);
    await userEvent.type(search, "data eng");
    expect(screen.queryByRole("article", { name: CARD_92.job.title })).toBeNull();
    expect(screen.getByRole("article", { name: CARD_60.job.title })).toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.type(search, "python");
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  test("source filters by portal, multi-select, and found via", async () => {
    const wd = { ...CARD_60, id: 20, job: { ...CARD_60.job, title: "WD Role", portal: "workday" } };
    const li = { ...CARD_60, id: 21, found_label: "Recommended", job: { ...CARD_60.job, title: "LI Role", portal: "linkedin" } };
    const nk = { ...CARD_92, portal_label: "Naukri · Workday" };
    mockFetch({ ...base, "/api/review": rv([nk, wd, li]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    const sheet = await openFilters();
    const source = grp(sheet, "Source");
    expect(within(source).getAllByRole("button").map((b) => b.textContent)).toEqual(["Naukri", "Workday", "LinkedIn"]);
    await userEvent.click(within(source).getByRole("button", { name: "Naukri" })); // by portal, not portal_label
    expect(screen.getAllByRole("article", { hidden: true })).toHaveLength(1);
    await userEvent.click(within(source).getByRole("button", { name: "LinkedIn" }));
    expect(within(source).getByRole("button", { name: "LinkedIn" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Show 2 jobs" })).toBeInTheDocument();
    await userEvent.click(within(grp(sheet, "Found via")).getByRole("button", { name: "Recommended" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument(); // AND across groups
    await userEvent.click(within(grp(sheet, "Found via")).getByRole("button", { name: "Recommended" }));
    expect(screen.getByRole("button", { name: "Filters · 2", hidden: true })).toBeInTheDocument();
  });

  test("company tag and rating filters; unrated jobs stay under a rating filter", async () => {
    const mnc = { ...CARD_92, company: { key: "acc", rating: 3.2, rating_count: 10, tags: ["Foreign MNC"] } };
    const unrated = { ...CARD_60, company: { key: "x", rating: null, rating_count: null, tags: ["Startup"] } };
    mockFetch({ ...base, "/api/review": rv([mnc, unrated]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    const sheet = await openFilters();
    await userEvent.click(within(grp(sheet, "Company")).getByRole("button", { name: "Foreign MNC" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument();
    await userEvent.click(within(grp(sheet, "Company")).getByRole("button", { name: "Foreign MNC" }));
    await userEvent.click(within(grp(sheet, "Company rating")).getByRole("button", { name: "Hide ★ below 3.5" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument(); // the unrated one stays
  });

  test("work mode, posted and min score combine with AND", async () => {
    const fresh = { ...CARD_92, job: { ...CARD_92.job, posted_at: ago(2), work_mode: "hybrid" } };
    const old = { ...CARD_60, job: { ...CARD_60.job, posted_at: ago(24 * 5), work_mode: "remote" } };
    mockFetch({ ...base, "/api/review": rv([fresh, old]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    const sheet = await openFilters();
    expect(within(sheet).queryByRole("button", { name: "Office" })).toBeNull(); // only modes present
    await userEvent.click(within(sheet).getByRole("button", { name: "Posted ≤ 1d" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Posted ≤ 7d" }));
    expect(within(sheet).getByRole("button", { name: "Posted ≤ 1d" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Show 2 jobs" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Remote" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "80+" })); // CARD_60 scores 60
    expect(screen.getByRole("button", { name: "Show 0 jobs" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Show 0 jobs" }));
    expect(screen.getByText("No jobs match.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Filters" })).toBeInTheDocument();
  });

  test("location group shows the 8 most common places plus a search", async () => {
    const mk = (id: number, loc: string) => ({ ...CARD_92, id, job: { ...CARD_92.job, title: `J${id}`, location_text: loc } });
    const cards = [
      mk(1, "P1, P2"), mk(2, "P1, P2"), mk(3, "P1"),
      mk(4, "P3, P4, P5, P6, P7, P8, P9, Zed"),
    ];
    mockFetch({ ...base, "/api/review": rv(cards) });
    renderAt("/review");
    await card("J1");
    const sheet = await openFilters();
    const loc = grp(sheet, "Location");
    const names = () => within(loc).getAllByRole("button").map((b) => b.textContent);
    expect(names()).toHaveLength(8);
    expect(names().slice(0, 2)).toEqual(["P1", "P2"]); // by card count
    expect(names()).not.toContain("Zed");
    await userEvent.type(within(loc).getByRole("searchbox", { name: "Search places" }), "ze");
    expect(names()).toEqual(["Zed"]);
    await userEvent.click(within(loc).getByRole("button", { name: "Zed" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument();
  });

  test("multiple places match any; removing an active chip", async () => {
    const blr = { ...CARD_92, job: { ...CARD_92.job, location_text: "Bengaluru" } };
    const pune = { ...CARD_60, job: { ...CARD_60.job, location_text: "Pune / Remote" } };
    const other = { ...CARD_92, id: 9, job: { ...CARD_92.job, title: "Chennai Role", location_text: "Chennai" } };
    mockFetch({ ...base, "/api/review": rv([blr, pune, other]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    let sheet = await openFilters();
    await userEvent.click(within(grp(sheet, "Location")).getByRole("button", { name: "Pune" }));
    await userEvent.click(within(grp(sheet, "Location")).getByRole("button", { name: "Bengaluru" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Show 2 jobs" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.queryByRole("article", { name: "Chennai Role" })).toBeNull();
    const active = screen.getByRole("group", { name: "Active filters" });
    expect(screen.getByRole("button", { name: "Filters · 2" })).toBeInTheDocument();
    await userEvent.click(within(active).getByRole("button", { name: "Remove Pune" }));
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Filters · 1" })).toBeInTheDocument();
    sheet = await openFilters();
    expect(within(grp(sheet, "Location")).getByRole("button", { name: "Bengaluru" })).toHaveAttribute("aria-pressed", "true");
  });

  test("Clear all in the sheet resets every filter", async () => {
    mockFetch({ ...base, "/api/review": rv([CARD_92, CARD_60]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    const sheet = await openFilters();
    await userEvent.click(within(grp(sheet, "Min score")).getByRole("button", { name: "70+" }));
    await userEvent.click(within(grp(sheet, "Found via")).getByRole("button", { name: "Search" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Clear all" }));
    expect(screen.getByRole("button", { name: "Show 2 jobs" })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Active filters" })).toBeNull();
    expect(within(grp(sheet, "Min score")).getByRole("button", { name: "70+" })).toHaveAttribute("aria-pressed", "false");
  });

  test("filters round-trip through the URL (comma-separated)", async () => {
    const wd = { ...CARD_60, id: 20, job: { ...CARD_60.job, title: "WD Role", portal: "workday" } };
    mockFetch({ ...base, "/api/review": rv([CARD_92, wd]) });
    renderAt("/review?source=naukri,workday&score=60");
    await card(CARD_92.job.title);
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Filters · 3" })).toBeInTheDocument();
    const sheet = await openFilters();
    expect(within(grp(sheet, "Source")).getByRole("button", { name: "Naukri" })).toHaveAttribute("aria-pressed", "true");
    expect(within(grp(sheet, "Source")).getByRole("button", { name: "Workday" })).toHaveAttribute("aria-pressed", "true");
    expect(within(grp(sheet, "Min score")).getByRole("button", { name: "60+" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(grp(sheet, "Source")).getByRole("button", { name: "Workday" }));
    expect(screen.getByRole("button", { name: "Show 1 jobs" })).toBeInTheDocument();
  });

  test("search covers the job's skills, not only matched keywords", async () => {
    const k8s = { ...CARD_60, job: { ...CARD_60.job, skills: ["Kubernetes", "Terraform"] } };
    mockFetch({ ...base, "/api/review": rv([CARD_92, k8s]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search jobs" }), "kubern");
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getByRole("article", { name: CARD_60.job.title })).toBeInTheDocument();
  });

  test("skipped cards say when they were skipped, not their last error", async () => {
    const sk = { ...CARD_92, status: "skipped", updated_at: ago(2), last_error: "Old apply error" };
    mockFetch({ ...base, "/api/review": rv([], [], [sk]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Skipped 1" }));
    const c = await card(CARD_92.job.title);
    expect(within(c).getByText("Skipped · 2h ago")).toBeInTheDocument();
    expect(screen.queryByText(/Old apply error/)).toBeNull();
  });

  test("a job the employer closed says so in Skipped", async () => {
    const sk = { ...CARD_92, status: "skipped", updated_at: ago(2), last_error: "Job closed — no longer accepting applications" };
    mockFetch({ ...base, "/api/review": rv([], [], [sk]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Skipped 1" }));
    const c = await card(CARD_92.job.title);
    expect(within(c).getByText("Closed by the employer · 2h ago")).toBeInTheDocument();
  });

  test("undoing a needs-answer skip puts it back in Needs answer", async () => {
    let review = rv([], [CARD_NEEDS_ANSWER]);
    const calls = mockFetch({
      ...base,
      get "/api/review"() { return review; },
      get "POST /api/applications/3/skip"() {
        review = rv([], [], [{ ...CARD_NEEDS_ANSWER, status: "skipped" }]);
        return { ...CARD_NEEDS_ANSWER, status: "skipped" };
      },
      "POST /api/applications/3/unskip": { ...CARD_NEEDS_ANSWER, status: "needs_answer" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Needs answer 1" }));
    await userEvent.click(within(await card(CARD_NEEDS_ANSWER.job.title)).getByRole("button", { name: "Skip" }));
    await waitFor(() => expect(segment("Skipped 1")).toBeInTheDocument());
    // Hold the review refetch, so what shows is where Undo put the card, not the server's list.
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
      String(input) === "/api/review" ? new Promise<Response>(() => {}) : real(input, init));
    await userEvent.click(await within(await screen.findByRole("status")).findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/3/unskip"]));
    await waitFor(() => expect(segment("Needs answer 1")).toBeInTheDocument());
    expect(segment("New 0")).toBeInTheDocument();
    expect(segment("Skipped 0")).toBeInTheDocument();
  });

  test("segments show counts and lists", async () => {
    const skipped = { ...CARD_60, id: 4, status: "skipped", job: { ...CARD_60.job, title: "Old Skipped Role" } };
    mockFetch({ ...base, "/api/review": rv([CARD_92], [CARD_NEEDS_ANSWER, { ...CARD_NEEDS_ANSWER, id: 6 }], [skipped]) });
    renderAt("/review");
    await card(CARD_92.job.title);
    expect(segment("New 1")).toHaveAttribute("aria-pressed", "true");
    expect(segment("Needs answer 2")).toHaveAttribute("aria-pressed", "false");
    expect(segment("Skipped 1")).toBeInTheDocument();
    expect(screen.queryByText("Old Skipped Role")).toBeNull();
    await userEvent.click(segment("Skipped 1"));
    const sk = await card("Old Skipped Role");
    expect(screen.queryByRole("article", { name: CARD_92.job.title })).toBeNull();
    expect(within(sk).queryByRole("button", { name: "Apply" })).toBeNull();
    await userEvent.click(segment("Needs answer 2"));
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  test("a skipped card's menu has only the posting link", async () => {
    const sk = { ...CARD_92, status: "skipped" };
    const inboxOnly = { ...sk, id: 8, invite: { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null }, job: { ...CARD_92.job, title: "Inbox Role", url: "https://www.naukri.com/mnjuser/inbox", external_url: null } };
    mockFetch({ ...base, "/api/review": rv([], [], [sk, inboxOnly]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Skipped 2" }));
    expect(within(await card("Inbox Role")).queryByRole("button", { name: "More actions" })).toBeNull();
    const sheet = await openMenu(CARD_92.job.title);
    expect(within(sheet).getByRole("link", { name: "Company site" })).toBeInTheDocument();
    expect(within(sheet).queryByRole("button", { name: "Skip" })).toBeNull();
  });

  test("an older backend without skipped still renders", async () => {
    mockFetch({ ...base, "/api/review": { ready: [CARD_92], needs_answer: [] } });
    renderAt("/review");
    await card(CARD_92.job.title);
    expect(segment("Skipped 0")).toBeInTheDocument();
  });

  test("skip shows Undo and unskip restores", async () => {
    let review = rv([CARD_92, CARD_60]);
    const calls = mockFetch({
      ...base,
      get "/api/review"() { return review; },
      get "POST /api/applications/1/skip"() {
        review = rv([CARD_60], [], [{ ...CARD_92, status: "skipped" }]);
        return { ...CARD_92, status: "skipped" };
      },
      get "POST /api/applications/1/unskip"() {
        review = rv([CARD_92, CARD_60]);
        return { ...CARD_92, status: "matched" };
      },
    });
    renderAt("/review");
    const sheet = await openMenu(CARD_92.job.title);
    await userEvent.click(within(sheet).getByRole("button", { name: "Skip" }));
    await waitFor(() => expect(screen.queryByRole("article", { name: CARD_92.job.title })).toBeNull());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls).toContainEqual(["POST", "/api/applications/1/skip"]);
    expect(segment("Skipped 1")).toBeInTheDocument();
    await waitFor(() => expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(1));
    const toast = await screen.findByRole("status");
    expect(toast).toHaveTextContent("Skipped");
    await userEvent.click(within(toast).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/1/unskip"]));
    expect(await card(CARD_92.job.title)).toBeInTheDocument();
    expect(segment("Skipped 0")).toBeInTheDocument();
  });

  test("an unskip the server refuses says Can't undo", async () => {
    mockFetch({
      ...base,
      "/api/review": rv([CARD_92]),
      "POST /api/applications/1/skip": { ...CARD_92, status: "skipped" },
      "POST /api/applications/1/unskip": [409, { detail: "Can't undo" }],
    });
    renderAt("/review");
    const sheet = await openMenu(CARD_92.job.title);
    await userEvent.click(within(sheet).getByRole("button", { name: "Skip" }));
    await userEvent.click(await within(await screen.findByRole("status")).findByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Can't undo")).toBeInTheDocument();
  });

  test("tapping card opens job details", async () => {
    function JobProbe() {
      return <p>Job page {useParams().appId}</p>;
    }
    mockFetch({ ...base, "/api/review": rv([CARD_92]) });
    renderAt(
      "/review",
      <ToastHost>
        <Routes>
          <Route path="/review" element={<Review />} />
          <Route path="/job/:appId" element={<JobProbe />} />
        </Routes>
      </ToastHost>,
    );
    const c = await card(CARD_92.job.title);
    expect(within(c).getByRole("link", { name: CARD_92.job.title })).toHaveAttribute("href", "/job/1");
    await userEvent.click(within(c).getByText(/Zeta · Bengaluru/));
    expect(await screen.findByText("Job page 1")).toBeInTheDocument();
  });

  test("the card's buttons do not open job details", async () => {
    mockFetch({ ...base, "/api/review": rv([CARD_92]) });
    renderAt(
      "/review",
      <ToastHost>
        <Routes>
          <Route path="/review" element={<Review />} />
          <Route path="/job/:appId" element={<p>Job page</p>} />
        </Routes>
      </ToastHost>,
    );
    await openMenu(CARD_92.job.title);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText("Job page")).toBeNull();
  });

  describe("quick Apply follows existing rules", () => {
    test("a Naukri job applies here", async () => {
      const calls = mockFetch({ ...base, "/api/review": rv([CARD_92]), "POST /api/applications/1/apply": { ...CARD_92, status: "queued" } });
      renderAt("/review");
      await userEvent.click(within(await card(CARD_92.job.title)).getByRole("button", { name: "Apply" }));
      await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/1/apply"]));
    });

    test("a Naukri to Workday job offers Apply, which the app does itself", async () => {
      const wd = { ...CARD_60, job: { ...CARD_60.job, external_kind: "workday", external_url: "https://x.wd3.myworkdayjobs.com/S/job/A_1" } };
      const calls = mockFetch({ ...base, "/api/review": rv([wd]), [`POST /api/applications/${wd.id}/apply`]: { ...wd, status: "queued" } });
      renderAt("/review");
      const c = await card(wd.job.title);
      expect(within(c).queryByRole("link", { name: "Company site" })).toBeNull();
      const sheet = await openMenu(wd.job.title);
      expect(within(sheet).getByRole("link", { name: "Company site" })).toHaveAttribute("href", "https://x.wd3.myworkdayjobs.com/S/job/A_1");
      expect(within(sheet).queryByRole("button", { name: "Mark applied" })).toBeNull();
      await userEvent.keyboard("{Escape}");
      await userEvent.click(within(c).getByRole("button", { name: "Apply" }));
      await waitFor(() => expect(calls).toContainEqual(["POST", `/api/applications/${wd.id}/apply`]));
    });

    test("an external job links to the company site and offers Mark applied, no Apply", async () => {
      const ext = { ...CARD_60, job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } };
      let review = rv([ext]);
      const calls = mockFetch({
        ...base,
        get "/api/review"() { return review; },
        get "POST /api/applications/2/mark-applied"() {
          review = rv();
          return { ...ext, status: "applied" };
        },
      });
      renderAt("/review");
      const c = await card(ext.job.title);
      const a = within(c).getByRole("link", { name: "Company site" });
      expect(a).toHaveAttribute("href", "https://careers.x.com/a");
      expect(a).toHaveAttribute("target", "_blank");
      expect(a).toHaveAttribute("rel", "noopener noreferrer");
      expect(within(c).queryByRole("button", { name: "Apply" })).toBeNull();
      const sheet = await openMenu(ext.job.title);
      expect(within(sheet).getByRole("link", { name: "Company site" })).toHaveAttribute("href", "https://careers.x.com/a");
      await userEvent.click(within(sheet).getByRole("button", { name: "Mark applied" }));
      await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/2/mark-applied"]));
      await waitFor(() => expect(screen.queryByRole("article", { name: ext.job.title })).toBeNull());
    });

    test("an external card with can_takeover offers Take over (remote browser) in its menu", async () => {
      const ext = { ...CARD_60, can_takeover: true, job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } };
      const calls = mockFetch({ ...base, "/api/review": rv([ext]), [`POST /api/applications/${ext.id}/takeover`]: { status: "takeover" } });
      renderAt("/review");
      const sheet = await openMenu(ext.job.title);
      await userEvent.click(within(sheet).getByRole("button", { name: "Take over (remote browser)" }));
      await waitFor(() => expect(calls).toContainEqual(["POST", `/api/applications/${ext.id}/takeover`]));
    });

    test("an external card without can_takeover has no Take over", async () => {
      const ext = { ...CARD_60, job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } };
      mockFetch({ ...base, "/api/review": rv([ext]) });
      renderAt("/review");
      const sheet = await openMenu(ext.job.title);
      expect(within(sheet).queryByRole("button", { name: /Take over/ })).toBeNull();
    });

    test("a form invite has no Apply", async () => {
      const inv = { ...CARD_92, invite: { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null } };
      mockFetch({ ...base, "/api/review": rv([inv]) });
      renderAt("/review");
      const c = await card(inv.job.title);
      expect(within(c).getByText("Open form")).toBeInTheDocument();
      expect(within(c).queryByRole("button", { name: "Apply" })).toBeNull();
    });

    test("a direct invite keeps Apply", async () => {
      const inv = { ...CARD_92, invite: { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null } };
      mockFetch({ ...base, "/api/review": rv([inv]) });
      renderAt("/review");
      const c = await card(inv.job.title);
      expect(within(c).getByRole("button", { name: "Apply" })).toBeInTheDocument();
      expect(within(await openMenu(inv.job.title)).getByRole("button", { name: "Skip" })).toBeInTheDocument();
    });
  });

  test("failed mark-applied restores card and toasts", async () => {
    mockFetch({
      ...base,
      "/api/review": rv([CARD_60]),
      "POST /api/applications/2/mark-applied": [409, { detail: "Cannot change from skipped" }],
    });
    renderAt("/review");
    const sheet = await openMenu(CARD_60.job.title);
    await userEvent.click(within(sheet).getByRole("button", { name: "Mark applied" }));
    expect(await screen.findByText("Cannot change from skipped")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: CARD_60.job.title })).toBeInTheDocument();
  });

  test("job tags show proper-case labels", async () => {
    mockFetch({ ...base, "/api/review": rv([{ ...CARD_92, portal_label: "" }]) });
    renderAt("/review");
    const c = await card(CARD_92.job.title);
    expect(within(c).getByText("Naukri")).toBeInTheDocument();
    expect(within(c).getByText("Hybrid")).toBeInTheDocument();
  });

  test("apply queues and toasts", async () => {
    const calls = mockFetch({
      ...base,
      "/api/review": rv([CARD_92]),
      "POST /api/applications/1/apply": { ...CARD_92, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(within(await card(CARD_92.job.title)).getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(calls).toContainEqual(["POST", "/api/applications/1/apply"]);
    await waitFor(() => expect(calls.filter((c) => c[1] === "/api/review").length).toBeGreaterThan(1));
  });

  test("the menu links to the posting", async () => {
    mockFetch({ ...base, "/api/review": rv([CARD_92]) });
    renderAt("/review");
    const a = within(await openMenu(CARD_92.job.title)).getByRole("link", { name: "Company site" });
    expect(a).toHaveAttribute("href", CARD_92.job.url);
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
  });

  test("an invite from the inbox has no posting link", async () => {
    const inv = { ...CARD_92, invite: { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null }, job: { ...CARD_92.job, url: "https://www.naukri.com/mnjuser/inbox", external_url: null } };
    mockFetch({ ...base, "/api/review": rv([inv]) });
    renderAt("/review");
    expect(within(await openMenu(inv.job.title)).queryByRole("link", { name: "Company site" })).toBeNull();
  });

  test("needs answer renders choice pills and posts answers", async () => {
    const calls = mockFetch({
      ...base,
      "/api/review": rv([], [CARD_NEEDS_ANSWER]),
      "POST /api/applications/3/answers": { ...CARD_NEEDS_ANSWER, status: "queued" },
    });
    renderAt("/review");
    const sheet = await openStepper(CARD_NEEDS_ANSWER.job.title);
    expect(within(sheet).getByText("Saved to your answer bank")).toBeInTheDocument();
    expect(within(sheet).getByText("1 of 2")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByText("30 days"));
    await userEvent.click(within(sheet).getByRole("button", { name: "Next" }));
    await userEvent.type(within(sheet).getByLabelText("Expected CTC (LPA)"), "40");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save & apply" }));
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/3/answers", {
        answers: [{ question: "Notice period?", answer: "30 days" }, { question: "Expected CTC (LPA)", answer: "40" }],
      }]),
    );
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  test("closing the answer sheet keeps the card's answers", async () => {
    mockFetch({ ...base, "/api/review": rv([], [CARD_NEEDS_ANSWER, { ...CARD_NEEDS_ANSWER, id: 6, job: { ...CARD_NEEDS_ANSWER.job, title: "Other Role" } }]) });
    renderAt("/review");
    let sheet = await openStepper(CARD_NEEDS_ANSWER.job.title);
    await userEvent.click(within(sheet).getByText("30 days"));
    await userEvent.keyboard("{Escape}");
    // Another card starts empty.
    await userEvent.click(within(await card("Other Role")).getByRole("button", { name: "Answer questions" }));
    sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    expect(within(sheet).getByText("30 days")).toHaveAttribute("aria-pressed", "false");
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(await card(CARD_NEEDS_ANSWER.job.title)).getByRole("button", { name: "Answer questions" }));
    sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    expect(within(sheet).getByText("2 of 2")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Back" }));
    expect(within(sheet).getByText("30 days")).toHaveAttribute("aria-pressed", "true");
  });

  test("a failed answer save keeps the stepper open", async () => {
    const c = { ...CARD_NEEDS_ANSWER, pending_questions: [{ text: "Shift?", kind: "text", options: [] }] };
    mockFetch({ ...base, "/api/review": rv([], [c]), "POST /api/applications/3/answers": [422, { detail: "Every pending question needs an answer" }] });
    renderAt("/review");
    const sheet = await openStepper(c.job.title);
    await userEvent.type(within(sheet).getByLabelText("Shift?"), "Day");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save & apply" }));
    expect(await screen.findByText("Every pending question needs an answer")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Answer questions" })).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "Save & apply" })).toBeEnabled();
  });

  test("a needs-answer card has no quick Apply", async () => {
    mockFetch({ ...base, "/api/review": rv([], [CARD_NEEDS_ANSWER]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Needs answer 1" }));
    expect(within(await card(CARD_NEEDS_ANSWER.job.title)).queryByRole("button", { name: "Apply" })).toBeNull();
  });

  test("date questions show a picker of their granularity and post ISO answers", async () => {
    const c = {
      ...CARD_NEEDS_ANSWER,
      pending_questions: [
        { text: "Work Experience — From", kind: "date", options: ["month"] },
        { text: "Date of birth", kind: "date", options: ["date"] },
        { text: "Education — To", kind: "date", options: ["year"] },
      ],
    };
    const calls = mockFetch({
      ...base,
      "/api/review": rv([], [c]),
      "POST /api/applications/3/answers": { ...c, status: "queued" },
    });
    renderAt("/review");
    const sheet = await openStepper(c.job.title);
    const next = () => within(sheet).getByRole("button", { name: "Next" });
    const month = within(sheet).getByLabelText("Work Experience — From") as HTMLInputElement;
    expect(month.type).toBe("month");
    fireEvent.change(month, { target: { value: "2023-07" } });
    await userEvent.click(next());
    const day = within(sheet).getByLabelText("Date of birth") as HTMLInputElement;
    expect(day.type).toBe("date");
    fireEvent.change(day, { target: { value: "1990-01-31" } });
    await userEvent.click(next());
    const year = within(sheet).getByLabelText("Education — To") as HTMLInputElement;
    expect(year.inputMode).toBe("numeric");
    const save = within(sheet).getByRole("button", { name: "Save & apply" });
    await userEvent.type(year, "20x15");
    expect(year.value).toBe("2015");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/3/answers", {
        answers: [
          { question: "Work Experience — From", answer: "2023-07" },
          { question: "Date of birth", answer: "1990-01-31" },
          { question: "Education — To", answer: "2015" },
        ],
      }]),
    );
  });

  test("a year answer needs four digits", async () => {
    const c = { ...CARD_NEEDS_ANSWER, pending_questions: [{ text: "Education — To", kind: "date", options: ["year"] }] };
    mockFetch({ ...base, "/api/review": rv([], [c]) });
    renderAt("/review");
    const sheet = await openStepper(c.job.title);
    await userEvent.type(within(sheet).getByLabelText("Education — To"), "201");
    expect(within(sheet).getByRole("button", { name: "Save & apply" })).toBeDisabled();
  });

  test("each step waits for a valid answer", async () => {
    mockFetch({ ...base, "/api/review": rv([], [CARD_NEEDS_ANSWER]) });
    renderAt("/review");
    const sheet = await openStepper(CARD_NEEDS_ANSWER.job.title);
    expect(within(sheet).getByRole("button", { name: "Next" })).toBeDisabled();
    await userEvent.click(within(sheet).getByText("Immediate"));
    await userEvent.click(within(sheet).getByRole("button", { name: "Next" }));
    const save = within(sheet).getByRole("button", { name: "Save & apply" });
    expect(save).toBeDisabled();
    await userEvent.type(within(sheet).getByLabelText("Expected CTC (LPA)"), "40");
    expect(save).toBeEnabled();
  });

  test("an external job shows its company-site tag", async () => {
    const ext = { ...CARD_60, portal_label: "Naukri → company site", job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } };
    mockFetch({ ...base, "/api/review": rv([ext]) });
    renderAt("/review");
    expect(within(await card(ext.job.title)).getByText("Naukri → company site")).toBeInTheDocument();
  });

  test("segmented control switches lists; empty state shows next scan", async () => {
    mockFetch({ ...base, "/api/review": rv([], [CARD_60]) });
    renderAt("/review");
    expect(await screen.findByRole("button", { name: "Needs answer 1" })).toBeInTheDocument();
    expect(await screen.findByText(/^All caught up\. Next scan in \d+ min$/)).toBeInTheDocument();
    await userEvent.click(segment("Needs answer 1"));
    expect(screen.getByRole("article", { name: CARD_60.job.title })).toBeInTheDocument();
  });

  test("empty state uses the soonest scan over portals", async () => {
    const soon = { ...NAUKRI_PORTAL, portal: "workday", next_scan_at: new Date(Date.now() + 2.5 * 60000).toISOString() };
    mockFetch({ ...base, "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [NAUKRI_PORTAL, soon] } }, "/api/review": rv() });
    renderAt("/review");
    expect(await screen.findByText("All caught up. Next scan in 3 min")).toBeInTheDocument();
  });

  test("empty state says an overdue scan is overdue", async () => {
    const overdue = { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, next_scan_at: new Date(Date.now() - 60000).toISOString() }] } };
    mockFetch({ ...base, "/api/home": overdue, "/api/review": rv() });
    renderAt("/review");
    expect(await screen.findByText("All caught up. Scan overdue")).toBeInTheDocument();
  });

  test("multi-select sends an array", async () => {
    const c = { ...CARD_NEEDS_ANSWER, id: 5, pending_questions: [{ text: "Skills?", kind: "multi", options: ["Go", "Rust", "Python"] }] };
    const calls = mockFetch({
      ...base,
      "/api/review": rv([], [c]),
      "POST /api/applications/5/answers": { ...c, status: "queued" },
    });
    renderAt("/review");
    const sheet = await openStepper(c.job.title);
    await userEvent.click(within(sheet).getByText("Go"));
    await userEvent.click(within(sheet).getByText("Python"));
    await userEvent.click(within(sheet).getByRole("button", { name: "Save & apply" }));
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/5/answers", { answers: [{ question: "Skills?", answer: ["Go", "Python"] }] }]),
    );
  });
});

describe("Review needs answer escape hatches", () => {
  test.each([
    ["Skip", "skip"],
    ["Mark applied", "mark-applied"],
  ])("%s on a needs-answer card calls %s", async (label, action) => {
    const done = { ...CARD_NEEDS_ANSWER, status: action === "skip" ? "skipped" : "applied" };
    let review = rv([], [CARD_NEEDS_ANSWER]);
    const calls = mockFetch({
      ...base,
      get "/api/review"() { return review; },
      get [`POST /api/applications/3/${action}`]() {
        review = action === "skip" ? rv([], [], [done]) : rv();
        return done;
      },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Needs answer 1" }));
    await userEvent.click(within(await card(CARD_NEEDS_ANSWER.job.title)).getByRole("button", { name: label }));
    await waitFor(() => expect(calls).toContainEqual(["POST", `/api/applications/3/${action}`]));
    await waitFor(() => expect(screen.queryByRole("article", { name: CARD_NEEDS_ANSWER.job.title })).toBeNull());
  });

  test("a choice question without options is answered as text", async () => {
    const c = { ...CARD_NEEDS_ANSWER, pending_questions: [{ text: "Shift?", kind: "choice", options: [] }] };
    const calls = mockFetch({
      ...base,
      "/api/review": rv([], [c]),
      "POST /api/applications/3/answers": { ...c, status: "queued" },
    });
    renderAt("/review");
    const sheet = await openStepper(c.job.title);
    await userEvent.type(within(sheet).getByLabelText("Shift?"), "Day");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save & apply" }));
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/3/answers", { answers: [{ question: "Shift?", answer: "Day" }] }]),
    );
  });

  test("apply toast says when the queue is holding", async () => {
    mockFetch({
      ...base,
      "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, queued: 1, queue_wait: "Outside active hours" }] } },
      "/api/review": rv([CARD_92]),
      "POST /api/applications/1/apply": { ...CARD_92, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(within(await card(CARD_92.job.title)).getByRole("button", { name: "Apply" }));
    expect(await screen.findByText("Queued — will apply in active hours")).toBeInTheDocument();
  });

  test("form invite shows Open form and Mark applied, no Apply", async () => {
    const inv = { ...CARD_92, invite: { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null } };
    const calls = mockFetch({
      ...base,
      "/api/review": rv([inv]),
      "POST /api/applications/1/mark-applied": { ...inv, status: "applied" },
    });
    renderAt("/review");
    const c = await card(inv.job.title);
    const a = within(c).getByText("Open form").closest("a");
    expect(a).toHaveAttribute("href", "https://forms.example/x");
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(within(c).queryByRole("button", { name: "Apply" })).toBeNull();
    await userEvent.click(within(c).getByRole("button", { name: "Mark applied" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/1/mark-applied"]));
  });

  test("form invite with non-https url shows no link", async () => {
    const inv = { ...CARD_92, invite: { kind: "form" as const, source: "pro", form_url: "javascript:alert(1)", message: "", reply_to: null } };
    mockFetch({ ...base, "/api/review": rv([inv]) });
    renderAt("/review");
    await screen.findByText("Mark applied");
    expect(screen.queryByText("Open form")).toBeNull();
  });

  test("mail invite shows message and mailto", async () => {
    const message = "Line1\nLine2\nLine3\nLine4\nLine5 <b>x</b>";
    const inv = { ...CARD_92, invite: { kind: "mail" as const, source: "nvite", form_url: null, message, reply_to: "hr@acme.com" } };
    mockFetch({ ...base, "/api/review": rv([inv]) });
    renderAt("/review");
    expect(await screen.findByText("hr@acme.com")).toHaveAttribute("href", "mailto:hr@acme.com");
    expect(screen.getByText(/Line4/)).toBeInTheDocument();
    expect(screen.queryByText(/Line5/)).toBeNull();
    await userEvent.click(screen.getByText("Show more"));
    expect(screen.getByText(/Line5 <b>x<\/b>/)).toBeInTheDocument();
    expect(screen.getByText("Mark applied")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();
  });

  test("direct invite keeps Apply and Skip", async () => {
    const inv = { ...CARD_92, invite: { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null } };
    mockFetch({ ...base, "/api/review": rv([inv]) });
    renderAt("/review");
    expect(within(await card(inv.job.title)).getByRole("button", { name: "Apply" })).toBeInTheDocument();
    expect(within(await openMenu(inv.job.title)).getByRole("button", { name: "Skip" })).toBeInTheDocument();
  });

  test("malformed reply_to gets no mailto link", async () => {
    const inv = { ...CARD_92, invite: { kind: "mail" as const, source: "pro", form_url: null, message: "hi", reply_to: "a@b.com?bcc=x@y.com" } };
    mockFetch({ ...base, "/api/review": rv([inv]) });
    renderAt("/review");
    const el = await screen.findByText("a@b.com?bcc=x@y.com");
    expect(el.closest("a")).toBeNull();
  });

  test("needs_answer form invite shows invite actions, not Answer questions", async () => {
    const inv = { ...CARD_NEEDS_ANSWER, invite: { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null } };
    mockFetch({ ...base, "/api/review": rv([], [inv]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: /Needs answer/ }));
    expect(await screen.findByText("Open form")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Answer questions" })).toBeNull();
  });
});

describe("Review state and refreshes", () => {
  const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

  test("segment, search and filters survive opening a job and Back", async () => {
    const other = { ...CARD_NEEDS_ANSWER, id: 6, job: { ...CARD_NEEDS_ANSWER.job, title: "Other Role", company: "Kite" } };
    const remote = { ...CARD_NEEDS_ANSWER, id: 4, job: { ...CARD_NEEDS_ANSWER.job, title: "Remote Role", work_mode: "remote" } };
    mockFetch({
      ...base,
      "/api/review": rv([CARD_92, CARD_60], [CARD_NEEDS_ANSWER, other, remote]),
      "/api/applications/3": { ...CARD_NEEDS_ANSWER, events: [] },
      "/api/resume": { name: "r.pdf" },
    });
    renderAt("/review");
    await card(CARD_92.job.title);
    await userEvent.click(screen.getByRole("button", { name: /^Needs answer/ }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search jobs" }), "zeta");
    await userEvent.click(within(await openFilters()).getByRole("button", { name: "Hybrid" }));
    await userEvent.keyboard("{Escape}");
    await sleep(400); // the search reaches the URL once typing pauses
    expect(screen.getAllByRole("article")).toHaveLength(1);
    await userEvent.click(screen.getByRole("link", { name: CARD_NEEDS_ANSWER.job.title }));
    await screen.findByRole("heading", { name: CARD_NEEDS_ANSWER.job.title, level: 2 });
    await userEvent.click(screen.getByRole("link", { name: "‹ Back" }));
    expect(await screen.findByRole("heading", { name: "Review" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Needs answer/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("searchbox", { name: "Search jobs" })).toHaveValue("zeta");
    expect(within(screen.getByRole("group", { name: "Active filters" })).getByRole("button", { name: "Remove Hybrid" })).toBeInTheDocument();
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.queryByRole("article", { name: "Other Role" })).toBeNull();
    expect(screen.queryByRole("article", { name: "Remote Role" })).toBeNull();
  });

  test("skip, apply and mark applied refresh the job's details and the Tracker", async () => {
    const spy = vi.spyOn(QueryClient.prototype, "invalidateQueries");
    try {
      mockFetch({
        ...base,
        "/api/review": rv([CARD_92, CARD_60]),
        "POST /api/applications/1/skip": { ...CARD_92, status: "skipped" },
        "POST /api/applications/2/mark-applied": { ...CARD_60, status: "applied" },
      });
      renderAt("/review");
      await userEvent.click(within(await openMenu(CARD_92.job.title)).getByRole("button", { name: "Skip" }));
      await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["application", "1"] }));
      expect(spy).toHaveBeenCalledWith({ queryKey: ["applications"] });
      await userEvent.click(within(await openMenu(CARD_60.job.title)).getByRole("button", { name: "Mark applied" }));
      await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ["application", "2"] }));
    } finally {
      spy.mockRestore();
    }
  });

  test("a failed action's rollback cannot bring back a card skipped meanwhile", async () => {
    mockFetch({ ...base, "/api/review": rv([CARD_92, CARD_60]) });
    renderAt("/review");
    await card(CARD_60.job.title);
    // The server from here on: job 1's skip fails (held in flight), job 2's skip succeeds.
    mockFetch({
      ...base,
      "/api/review": rv([CARD_92], [], [{ ...CARD_60, status: "skipped" }]),
      "POST /api/applications/1/skip": [500, { detail: "Server error" }],
      "POST /api/applications/2/skip": { ...CARD_60, status: "skipped" },
    });
    const inner = globalThis.fetch;
    let release = () => {};
    const gate = new Promise<void>((r) => (release = r));
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === "/api/applications/1/skip") await gate;
      return inner(input, init);
    });
    await userEvent.click(within(await openMenu(CARD_92.job.title)).getByRole("button", { name: "Skip" }));
    await userEvent.click(within(await openMenu(CARD_60.job.title)).getByRole("button", { name: "Skip" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Skipped"));
    release();
    expect(await screen.findByText("Server error")).toBeInTheDocument();
    // The rolled-back snapshot still held job 2 in New; the refetch after settling drops it.
    await waitFor(() => expect(screen.queryByRole("article", { name: CARD_60.job.title })).toBeNull());
    expect(await card(CARD_92.job.title)).toBeInTheDocument();
    expect(segment("Skipped 1")).toBeInTheDocument();
  });

  test("mark applied says so, from the menu and from an invite", async () => {
    const inv = { ...CARD_92, id: 4, invite: { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null } };
    mockFetch({
      ...base,
      "/api/review": rv([CARD_60, inv]),
      "POST /api/applications/2/mark-applied": { ...CARD_60, status: "applied" },
      "POST /api/applications/4/mark-applied": { ...inv, status: "applied" },
    });
    renderAt("/review");
    await userEvent.click(within(await openMenu(CARD_60.job.title)).getByRole("button", { name: "Mark applied" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Marked applied");
    cleanup();
    mockFetch({ ...base, "/api/review": rv([inv]), "POST /api/applications/4/mark-applied": { ...inv, status: "applied" } });
    renderAt("/review");
    await userEvent.click(within(await card(inv.job.title)).getByRole("button", { name: "Mark applied" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Marked applied");
  });

  test("mark applied on a needs-answer card says so", async () => {
    mockFetch({ ...base, "/api/review": rv([], [CARD_NEEDS_ANSWER]), "POST /api/applications/3/mark-applied": { ...CARD_NEEDS_ANSWER, status: "applied" } });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: /^Needs answer/ }));
    await userEvent.click(within(await card(CARD_NEEDS_ANSWER.job.title)).getByRole("button", { name: "Mark applied" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Marked applied");
  });

  test("a linkedin.com job gets Apply and Open on LinkedIn in the menu, another site says Company site", async () => {
    const li = { ...CARD_60, job: { ...CARD_60.job, portal: "linkedin", external_kind: "other", external_url: "https://www.linkedin.com/jobs/view/1" } };
    const gh = { ...CARD_92, job: { ...CARD_92.job, portal: "careers", external_kind: "other", external_url: "https://boards.greenhouse.io/x/1" } };
    mockFetch({ ...base, "/api/review": rv([li, gh]) });
    renderAt("/review");
    expect(within(await card(li.job.title)).getByRole("button", { name: "Apply" })).toBeInTheDocument();
    expect(within(await card(gh.job.title)).getByRole("link", { name: "Company site" })).toHaveAttribute("href", gh.job.external_url);
    const menu = await openMenu(li.job.title);
    expect(within(menu).getByRole("link", { name: "Open on LinkedIn" })).toBeInTheDocument();
  });

  test("a look-alike host is not LinkedIn, and a LinkedIn job without a link is never offered Apply", async () => {
    const fake = { ...CARD_60, job: { ...CARD_60.job, portal: "linkedin", external_kind: "other", external_url: "https://notlinkedin.com/x" } };
    const nokind = { ...CARD_92, job: { ...CARD_92.job, portal: "linkedin", external_kind: null, external_url: null } };
    mockFetch({ ...base, "/api/review": rv([fake, nokind]) });
    renderAt("/review");
    expect(within(await card(fake.job.title)).getByRole("link", { name: "Company site" })).toBeInTheDocument();
    expect(within(await card(fake.job.title)).queryByRole("button", { name: "Apply" })).toBeNull();
    expect(within(await card(nokind.job.title)).queryByRole("button", { name: "Apply" })).toBeNull();
  });

  test("a LinkedIn post's mail invite prefills the subject and the profile's template", async () => {
    const inv = {
      ...CARD_92,
      profile_name: "Backend",
      job: { ...CARD_92.job, title: "Data Engineer & ML", company: "Acme", portal: "linkedin_posts", external_kind: "other" },
      invite: { kind: "mail" as const, source: "linkedin_post", form_url: null, message: "We're hiring", reply_to: "hr@acme.com" },
    };
    const profile = { id: 3, ...NEW_PROFILE, name: "Backend", email_template: "Hi, applying for {role} at {company}." };
    mockFetch({ ...base, "/api/review": rv([inv]), "/api/profiles": [profile] });
    renderAt("/review");
    expect(await screen.findByRole("button", { name: "Compose with AI" })).toBeInTheDocument(); // sent from the app, tracked
    const link = await screen.findByRole("link", { name: /Phone mail app \(no resume\)/ });
    await waitFor(() => expect(link.getAttribute("href")).toContain("body="));
    const href = link.getAttribute("href")!;
    expect(href.startsWith("mailto:hr@acme.com?subject=")).toBe(true);
    expect(href).toContain("subject=" + encodeURIComponent("Application: Data Engineer & ML"));
    expect(href).toContain("body=" + encodeURIComponent("Hi, applying for Data Engineer & ML at Acme."));
  });

  test("a LinkedIn post's mail invite gets a subject even without a template", async () => {
    const inv = { ...CARD_92, invite: { kind: "mail" as const, source: "linkedin_post", form_url: null, message: "hi", reply_to: "hr@acme.com" } };
    mockFetch({ ...base, "/api/review": rv([inv]) });
    renderAt("/review");
    const link = await screen.findByRole("link", { name: /Phone mail app \(no resume\)/ });
    expect(link).toHaveAttribute("href", `mailto:hr@acme.com?subject=${encodeURIComponent("Application: " + inv.job.title)}`);
  });
});

describe("Review sort", () => {
  const job = (c: ApplicationCard, id: number, title: string, score: number, hours: number): ApplicationCard =>
    ({ ...c, id, score, job: { ...c.job, title, posted_at: ago(hours) } });
  const NAMES = ["Old strong", "Fresh strong", "Fresh weak"];
  const titles = () => screen.getAllByRole("article").map((a) => NAMES.find((n) => a.textContent?.includes(n)));

  test("best match by default; Newest puts the latest posted first and is remembered", async () => {
    localStorage.removeItem("review.sort");
    const old = job(CARD_92, 1, "Old strong", 90, 72);
    const fresh = job(CARD_60, 2, "Fresh weak", 50, 1);
    const freshStrong = job(CARD_60, 3, "Fresh strong", 80, 1);
    mockFetch({ ...base, "/api/review": rv([old, freshStrong, fresh]) });
    renderAt("/review");
    await card("Old strong");
    expect(titles()).toEqual(["Old strong", "Fresh strong", "Fresh weak"]);
    await userEvent.click(screen.getByRole("button", { name: "Newest" }));
    expect(titles()).toEqual(["Fresh strong", "Fresh weak", "Old strong"]);
    expect(localStorage.getItem("review.sort")).toBe("newest");
  });
});


test("Easiest: app first, then quick forms, accounts and by hand, best match within each", async () => {
  const { sortCards } = await import("./Review");
  const c = (id: number, effort: string, score: number) => ({ ...CARD_60, id, effort, score }) as ApplicationCard;
  const list = [c(1, "hand", 99), c(2, "form", 70), c(3, "account", 90), c(4, "app", 60), c(5, "form", 80)];
  expect(sortCards(list, "easy").map((x) => x.id)).toEqual([4, 5, 2, 3, 1]);
});

describe("sort by fit", () => {
  test("Best fit puts the highest fit first and jobs without a fit last", async () => {
    const { sortCards } = await import("./Review");
    const a = { ...CARD_60, id: 1, fit: 40 } as ApplicationCard;
    const b = { ...CARD_92, id: 2, fit: null } as ApplicationCard;
    const c = { ...CARD_60, id: 3, fit: 90 } as ApplicationCard;
    expect(sortCards([a, b, c], "fit").map((x) => x.id)).toEqual([3, 1, 2]);
  });
});

describe("finished by hand without a confirmation", () => {
  const handDone = { ...CARD_NEEDS_ANSWER, pending_questions: [], last_error: "Finished by hand, but no confirmation was seen — check the portal" };

  test("offers Mark applied and Apply again, not an empty question list", async () => {
    const calls = mockFetch({ ...base, "/api/review": rv([], [handDone]), "POST /api/applications/3/apply": { ...handDone, status: "queued" } });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: /^Needs answer/ }));
    const c = await card(handDone.job.title);
    expect(within(c).queryByRole("button", { name: "Answer questions" })).toBeNull();
    expect(within(c).getByText(handDone.last_error)).toBeInTheDocument();
    expect(within(c).getByRole("button", { name: "Mark applied" })).toBeInTheDocument();
    await userEvent.click(within(c).getByRole("button", { name: "Apply again" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/3/apply"]));
  });
});

test("a twin of a job already applied to on another site says so", async () => {
  const { twinNote } = await import("./Review");
  const c = { ...CARD_92, duplicate_of: { title: "AI / ML Engineer", site: "LinkedIn", status: "applied" } };
  expect(twinNote(c)).toBe("Looks like the same job you applied to on LinkedIn (“AI / ML Engineer”)");
  expect(twinNote({ ...CARD_92, duplicate_of: null })).toBeUndefined();
});

describe("Saved for later", () => {
  const ext = { ...CARD_60, job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } };

  test("the bookmark on a company-site card saves it, and Saved lists it with its site link", async () => {
    let review: Record<string, ApplicationCard[]> = rv([ext]);
    const calls = mockFetch({
      ...base,
      get "/api/review"() { return review; },
      get "PUT /api/applications/2/saved"() {
        const saved = { ...ext, saved_at: ago(0) };
        review = { ...rv([saved]), saved: [saved] };
        return saved;
      },
    });
    renderAt("/review");
    const c = await card(ext.job.title);
    await userEvent.click(within(c).getByRole("button", { name: "Save for later" }));
    await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/applications/2/saved", { saved: true }]));
    expect(await screen.findByText("Saved for later: Review › Saved")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: /^Saved/ }));
    const s = await card(ext.job.title);
    expect(within(s).getByText(/^Saved .* ago$/)).toBeInTheDocument();
    expect(within(s).getByRole("button", { name: "Remove from Saved" })).toHaveAttribute("aria-pressed", "true");
    expect(within(s).getByRole("link", { name: "Company site" })).toHaveAttribute("href", "https://careers.x.com/a");
  });

  test("an empty Saved list says how to save", async () => {
    mockFetch({ ...base, "/api/review": rv([ext]) });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: /^Saved/ }));
    expect(screen.getByText(/Tap the bookmark on any job/)).toBeInTheDocument();
  });
});

test("an Apply-here card has the bookmark beside Apply", async () => {
  mockFetch({ ...base, "/api/review": rv([CARD_92]) });
  renderAt("/review");
  const c = await card(CARD_92.job.title);
  expect(within(c).getByRole("button", { name: "Save for later" })).toBeInTheDocument();
  expect(within(c).getByRole("button", { name: "Apply" })).toBeInTheDocument();
});
