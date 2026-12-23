import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useNavigate } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { AppRoutes } from "../App";
import type { ApplicationDetail } from "../api/types";
import { CARD_92, DETAIL_FAILED, HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const ago = (hours: number) => new Date(Date.now() - hours * 3600_000).toISOString();
const LONG = Array.from({ length: 10 }, (_, i) => `Line ${i + 1} of the job description.`).join("\n");

const MATCHED: ApplicationDetail = {
  ...CARD_92,
  id: 5,
  status: "matched",
  job: { ...CARD_92.job, posted_at: ago(3) },
  events: [],
  description: LONG,
};
const NEEDS: ApplicationDetail = {
  ...MATCHED,
  status: "needs_answer",
  pending_questions: [
    { text: "Notice period?", kind: "choice", options: ["Immediate", "30 days"] },
    { text: "Expected CTC (LPA)", kind: "number", options: [] },
  ],
};
const WORKDAY = { ...MATCHED.job, external_kind: "workday", external_url: "https://db.wd3.myworkdayjobs.com/job/1" };
const EXTERNAL = { ...MATCHED.job, external_kind: "other", external_url: "https://careers.kite.example/2" };
const FORM_INVITE = { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null };

const base = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE, "/api/resume": { name: "resume.pdf", size_bytes: 1000, modified_at: ago(48) } };

/** Renders job details (replacing any earlier render in the same test). */
async function openDetails(detail: ApplicationDetail, extra: Record<string, unknown> = {}) {
  cleanup();
  const calls = mockFetch({ ...base, [`/api/applications/${detail.id}`]: detail, ...extra });
  renderAt(`/job/${detail.id}`);
  await screen.findByRole("heading", { name: detail.job.title });
  return calls;
}

const posts = (calls: unknown[][], path: string) => calls.filter(([m, p]) => m === "POST" && p === path);

/** Holds `POST path` in flight until the returned release() is called; other requests go through. */
function holdPost(path: string) {
  const real = globalThis.fetch;
  let release = () => {};
  const held = new Promise<void>((r) => (release = r));
  vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input) === path && (init?.method ?? "GET").toUpperCase() === "POST") await held;
    return real(input, init);
  });
  return () => release();
}

const button = (name: string) => screen.getByRole("button", { name });
const noButton = (name: string) => expect(screen.queryByRole("button", { name })).toBeNull();
const tags = (label: string) =>
  within(screen.getByRole("list", { name: label })).getAllByRole("listitem").map((li) => li.textContent);

describe("JobDetails", () => {
  test("Why this matches sentence covers no keywords, no profile and many keywords", async () => {
    await openDetails({ ...MATCHED, matched_keywords: [], profile_name: null });
    expect(screen.getByText("Scores 92; no keywords matched directly.")).toBeInTheDocument();
    expect(screen.getByText("No profile recorded")).toBeInTheDocument();
    await openDetails({ ...MATCHED, matched_keywords: ["a", "b", "c", "d"], profile_name: "Backend" });
    expect(screen.getByText("Scores 92 for your Backend profile because the posting asks for a, b and 2 more.")).toBeInTheDocument();
  });

  test("details shows header, match, collapsible description", async () => {
    await openDetails(MATCHED);
    expect(screen.queryByText("Z")).toBeNull(); // no letter logo: the company name, in display type, heads the page
    expect(screen.getByText("Zeta")).toBeInTheDocument();
    expect(screen.getByText("Bengaluru · 3h ago")).toBeInTheDocument();
    // Portal, source, work mode, job type and salary (the Review card no longer shows the last two).
    expect(tags("Job tags")).toEqual(["Naukri", "Search", "Hybrid", "Full-time", "₹30-40 LPA"]);

    const match = screen.getByRole("region", { name: "Why this matches" });
    expect(within(match).getByText("92")).toBeInTheDocument();
    expect(within(match).getByRole("img", { name: "Match 92%" })).toBeInTheDocument();
    expect(tags("Matched keywords")).toEqual(["python", "fastapi"]);
    // The profile that matched, and a sentence built from the card's own data.
    expect(within(match).getByText("Profile: Backend")).toBeInTheDocument();
    expect(within(match).getByText("Scores 92 for your Backend profile because the posting asks for python and fastapi.")).toBeInTheDocument();

    expect(tags("Skills")).toEqual(["Python", "FastAPI", "PostgreSQL"]);

    const desc = screen.getByText(/Line 1 of the job description/);
    expect(desc).toHaveClass("clamp");
    const more = button("Show more");
    expect(more).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(more);
    expect(desc).not.toHaveClass("clamp");
    expect(button("Show less")).toHaveAttribute("aria-expanded", "true");
  });

  test("a short description has no toggle; no salary, skills or description when empty", async () => {
    await openDetails({ ...MATCHED, description: "Build APIs." });
    expect(screen.getByText("Build APIs.")).toBeInTheDocument();
    noButton("Show more");
    await openDetails({ ...MATCHED, id: 6, description: "", job: { ...MATCHED.job, salary_text: "", job_type: null, skills: [] } });
    expect(tags("Job tags")).toEqual(["Naukri", "Search", "Hybrid"]);
    expect(screen.queryByRole("list", { name: "Skills" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Description" })).toBeNull();
  });

  test("an older backend without description still renders", async () => {
    const { description: _drop, ...old } = MATCHED;
    await openDetails(old as ApplicationDetail);
    expect(screen.queryByRole("heading", { name: "Description" })).toBeNull();
  });

  test("header falls back to the portal name and shows the Naukri → Workday label", async () => {
    await openDetails({ ...MATCHED, portal_label: "" });
    expect(tags("Job tags")[0]).toBe("Naukri");
    await openDetails({ ...MATCHED, id: 6, portal_label: "Naukri → Workday" });
    expect(tags("Job tags")[0]).toBe("Naukri → Workday");
  });

  test("header shows where a recommended job came from, and one Invite tag for an invite", async () => {
    await openDetails({ ...MATCHED, found_via: "reco_handpicked", found_label: "Handpicked" });
    expect(tags("Job tags")).toContain("Handpicked");
    const invite = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };
    await openDetails({ ...MATCHED, id: 6, invite, found_via: "invite", found_label: "Invite" });
    expect(tags("Job tags").filter((t) => t === "Invite")).toHaveLength(1);
    expect(tags("Job tags")).not.toContain("Search");
  });

  test("sticky bar actions per status", async () => {
    // A Naukri job: Apply · Skip · Company site.
    await openDetails(MATCHED);
    expect(button("Apply")).toBeInTheDocument();
    expect(button("Skip")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Company site" })).toHaveAttribute("href", MATCHED.job.url);
    noButton("Mark applied");

    // Naukri → Workday: the app applies, so Apply stays.
    await openDetails({ ...MATCHED, id: 6, job: WORKDAY });
    expect(button("Apply")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Company site" })).toHaveAttribute("href", WORKDAY.external_url);

    // Another company site: Company site + Mark applied, no Apply.
    await openDetails({ ...MATCHED, id: 7, job: EXTERNAL });
    noButton("Apply");
    expect(screen.getByRole("link", { name: "Company site" })).toHaveAttribute("href", EXTERNAL.external_url);
    expect(button("Mark applied")).toBeInTheDocument();

    // A form invite: no Apply.
    await openDetails({ ...MATCHED, id: 8, invite: FORM_INVITE });
    noButton("Apply");
    expect(screen.getByRole("link", { name: "Open form" })).toHaveAttribute("href", FORM_INVITE.form_url);
    expect(button("Mark applied")).toBeInTheDocument();

    // Needs answer: Answer questions, Skip, and Mark applied.
    await openDetails({ ...NEEDS, id: 10 });
    expect(button("Answer questions")).toBeInTheDocument();
    expect(button("Skip")).toBeInTheDocument();
    expect(button("Mark applied")).toBeInTheDocument();
    noButton("Apply");

    // A needs-answer form invite keeps the invite actions.
    await openDetails({ ...NEEDS, id: 11, invite: FORM_INVITE });
    noButton("Answer questions");
    expect(screen.getByRole("link", { name: "Open form" })).toBeInTheDocument();

    // Any other status: the status chip and the timeline.
    await openDetails({
      ...MATCHED,
      id: 12,
      status: "applied",
      chips: ["applied"],
      events: [{ kind: "applied", source: "naukri", detail: "Applied via Naukri", at: ago(1) }],
    });
    noButton("Apply");
    noButton("Answer questions");
    expect(screen.getByText("Applied")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Timeline" })).toBeInTheDocument();
    expect(screen.getByText(/Applied · naukri — Applied via Naukri/)).toBeInTheDocument();
  });

  test("a job that needs you says why; without questions it can be applied to again", async () => {
    await openDetails({ ...NEEDS, last_error: "Workday did not accept 'Job Title': Too long." });
    expect(screen.getByText("2 questions · Workday did not accept 'Job Title': Too long.")).toBeInTheDocument();
    const calls = await openDetails(
      { ...NEEDS, pending_questions: [], last_error: "Workday could not load the page" },
      { "POST /api/applications/5/apply": { ...NEEDS, status: "queued" } });
    expect(screen.getByRole("region", { name: "Needs you" })).toHaveTextContent("Workday could not load the page");
    noButton("Answer questions");
    await userEvent.click(button("Apply again"));
    await waitFor(() => expect(calls.filter((c) => c[0] === "POST").map((c) => c[1])).toEqual(["/api/applications/5/apply"]));
  });

  test("apply confirm sheet calls apply once", async () => {
    const calls = await openDetails(MATCHED, { "POST /api/applications/5/apply": { ...MATCHED, status: "queued" } });
    await userEvent.click(button("Apply"));
    const sheet = await screen.findByRole("dialog", { name: "Apply with resume.pdf?" });
    await userEvent.dblClick(within(sheet).getByRole("button", { name: "Confirm apply" }));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(calls.filter(([m, p]) => m === "POST" && p === "/api/applications/5/apply")).toHaveLength(1);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  test("Confirm apply: a double tap while the request is in flight sends one POST", async () => {
    const calls = await openDetails(MATCHED, { "POST /api/applications/5/apply": { ...MATCHED, status: "queued" } });
    const release = holdPost("/api/applications/5/apply");
    await userEvent.click(button("Apply"));
    const sheet = await screen.findByRole("dialog", { name: "Apply with resume.pdf?" });
    const confirm = within(sheet).getByRole("button", { name: "Confirm apply" });
    await userEvent.dblClick(confirm);
    await userEvent.click(confirm);
    release();
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(posts(calls, "/api/applications/5/apply")).toHaveLength(1);
  });

  test("navigating to another job does not carry the answers across", async () => {
    function GoTo6() {
      const navigate = useNavigate();
      return <button type="button" onClick={() => navigate("/job/6")}>Go to 6</button>;
    }
    const other = { ...NEEDS, id: 6, job: { ...NEEDS.job, title: "Other Role" } };
    mockFetch({ ...base, "/api/applications/5": NEEDS, "/api/applications/6": other });
    renderAt("/job/5", <><AppRoutes /><GoTo6 /></>);
    await screen.findByRole("heading", { name: NEEDS.job.title });
    await userEvent.click(button("Answer questions"));
    let sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    await userEvent.click(within(sheet).getByRole("button", { name: "30 days" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Next" }));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(button("Go to 6"));
    await screen.findByRole("heading", { name: "Other Role" });
    await userEvent.click(button("Answer questions"));
    sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    expect(within(sheet).getByText("1 of 2")).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "false");
  });

  test("apply confirm without a resume file still names the resume", async () => {
    await openDetails(MATCHED, { "/api/resume": 404 });
    await userEvent.click(button("Apply"));
    const sheet = await screen.findByRole("dialog", { name: "Apply with your resume?" });
    await userEvent.click(within(sheet).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("answer questions submits every answer once and toasts", async () => {
    const calls = await openDetails(NEEDS, { "POST /api/applications/5/answers": { ...NEEDS, status: "queued", pending_questions: [] } });
    await userEvent.click(button("Answer questions"));
    const sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    expect(within(sheet).getByText("1 of 2")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "30 days" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Next" }));
    await userEvent.type(within(sheet).getByLabelText("Expected CTC (LPA)"), "40");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save & apply" }));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(calls.filter(([m, p]) => m === "POST" && p === "/api/applications/5/answers")).toEqual([
      ["POST", "/api/applications/5/answers", {
        answers: [{ question: "Notice period?", answer: "30 days" }, { question: "Expected CTC (LPA)", answer: "40" }],
      }],
    ]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  test("closing the answer sheet keeps the answers", async () => {
    await openDetails(NEEDS);
    await userEvent.click(button("Answer questions"));
    let sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    await userEvent.click(within(sheet).getByRole("button", { name: "30 days" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Next" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(button("Answer questions"));
    sheet = await screen.findByRole("dialog", { name: "Answer questions" });
    expect(within(sheet).getByText("2 of 2")).toBeInTheDocument(); // back where it was left
    await userEvent.click(within(sheet).getByRole("button", { name: "Back" }));
    expect(within(sheet).getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "true");
  });

  test("skip on a needs-answer job shows Undo, which unskips", async () => {
    const calls = await openDetails(NEEDS, {
      "POST /api/applications/5/skip": { ...NEEDS, status: "skipped" },
      "POST /api/applications/5/unskip": { ...NEEDS, status: "needs_answer" },
    });
    await userEvent.click(button("Skip"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/skip"]));
    await userEvent.click(await within(await screen.findByRole("status")).findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/unskip"]));
  });

  test("skip shows Undo, which unskips", async () => {
    const calls = await openDetails(MATCHED, {
      "POST /api/applications/5/skip": { ...MATCHED, status: "skipped" },
      "POST /api/applications/5/unskip": { ...MATCHED, status: "matched" },
    });
    await userEvent.click(button("Skip"));
    await userEvent.click(await within(await screen.findByRole("status")).findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/unskip"]));
  });

  test("a queued job can be skipped from its screen, with Undo back to the queue", async () => {
    const QUEUED = { ...MATCHED, status: "queued" as const, chips: ["queued"] };
    const calls = await openDetails(QUEUED, {
      "POST /api/applications/5/skip": { ...QUEUED, status: "skipped" },
      "POST /api/applications/5/unskip": QUEUED,
    });
    noButton("Apply");
    await userEvent.click(button("Skip"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/skip"]));
    await userEvent.click(await within(await screen.findByRole("status")).findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/unskip"]));
  });

  test("mark applied on a company-site job", async () => {
    const calls = await openDetails({ ...MATCHED, job: EXTERNAL }, { "POST /api/applications/5/mark-applied": { ...MATCHED, status: "applied" } });
    await userEvent.click(button("Mark applied"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/mark-applied"]));
    expect(await screen.findByText("Marked applied")).toBeInTheDocument();
  });

  test("mark applied from the needs-answer bar", async () => {
    const calls = await openDetails(NEEDS, { "POST /api/applications/5/mark-applied": { ...NEEDS, status: "applied" } });
    const bar = document.querySelector(".sticky-bar") as HTMLElement;
    expect(within(bar).getAllByRole("button").map((b) => b.textContent)).toEqual(["Answer questions", "Mark applied", "Skip"]);
    await userEvent.click(within(bar).getByRole("button", { name: "Mark applied" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/5/mark-applied"]));
    expect(await screen.findByText("Marked applied")).toBeInTheDocument();
  });

  test("Back returns to where the job was opened", async () => {
    mockFetch({ ...base, "/api/applications/5": MATCHED, "/api/review": { ready: [MATCHED], needs_answer: [], skipped: [] } });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("link", { name: MATCHED.job.title }));
    await screen.findByRole("heading", { name: MATCHED.job.title });
    await userEvent.click(screen.getByRole("link", { name: "‹ Back" }));
    expect(await screen.findByRole("heading", { name: "Review" })).toBeInTheDocument();
  });

  test("an unknown application says so", async () => {
    mockFetch({ ...base, "/api/applications/99": [404, { detail: "Application not found" }] });
    renderAt("/job/99");
    expect(await screen.findByText("Application not found")).toBeInTheDocument();
  });
});

// Ported from ApplicationDetail: the Tracker detail route renders JobDetails.
describe("JobDetails from the Tracker", () => {
  test("failed shows reason screenshot and retry", async () => {
    const calls = mockFetch({
      ...base,
      "/api/applications/9": DETAIL_FAILED,
      "POST /api/applications/9/apply": { ...DETAIL_FAILED, status: "queued" },
    });
    renderAt("/tracker/9");
    expect(await screen.findByText("Apply button not found")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Screenshot/ })).toHaveAttribute("src", "/api/applications/9/screenshot");
    await userEvent.click(screen.getByText("Retry"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/apply"]));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
  });

  test("a failed Workday job offers Retry, and a double tap sends one apply", async () => {
    const failed = { ...DETAIL_FAILED, job: { ...DETAIL_FAILED.job, external_kind: "workday", external_url: "https://db.wd3.myworkdayjobs.com/job/1" } };
    const calls = mockFetch({ ...base, "/api/applications/9": failed, "POST /api/applications/9/apply": { ...failed, status: "queued" } });
    renderAt("/tracker/9");
    const retry = await screen.findByRole("button", { name: "Retry" });
    // Held in flight, as a real double tap is: once a refetch lands after success, Retry is free again.
    const release = holdPost("/api/applications/9/apply");
    await userEvent.dblClick(retry);
    release();
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(calls.filter(([m, p]) => m === "POST" && p === "/api/applications/9/apply")).toHaveLength(1);
  });

  test("Retry: a double tap while the request is in flight sends one POST", async () => {
    const calls = mockFetch({ ...base, "/api/applications/9": DETAIL_FAILED, "POST /api/applications/9/apply": { ...DETAIL_FAILED, status: "queued" } });
    renderAt("/tracker/9");
    const retry = await screen.findByRole("button", { name: "Retry" });
    const release = holdPost("/api/applications/9/apply");
    await userEvent.dblClick(retry);
    await userEvent.click(retry);
    release();
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(posts(calls, "/api/applications/9/apply")).toHaveLength(1);
  });

  test("after a successful Retry, a refetch that still says failed frees Retry again", async () => {
    // The worker failed fast: the refetch after the apply never sees queued.
    const calls = mockFetch({ ...base, "/api/applications/9": DETAIL_FAILED, "POST /api/applications/9/apply": { ...DETAIL_FAILED, status: "queued" } });
    renderAt("/tracker/9");
    const retry = await screen.findByRole("button", { name: "Retry" });
    await userEvent.click(retry);
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    const gets = () => calls.filter(([m, p]) => m === "GET" && p === "/api/applications/9").length;
    await waitFor(() => expect(gets()).toBe(2)); // the refetch after the apply
    // Tap until the lock frees (a tap while it is held sends nothing), never more than once after.
    await waitFor(async () => {
      if (posts(calls, "/api/applications/9/apply").length < 2) await userEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(posts(calls, "/api/applications/9/apply")).toHaveLength(2);
    });
  });

  test("a failed form invite or company-site job offers no Retry", async () => {
    const form = { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null };
    mockFetch({ ...base, "/api/applications/9": { ...DETAIL_FAILED, invite: form } });
    renderAt("/tracker/9");
    expect(await screen.findByText("Apply button not found")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.getByRole("button", { name: "Mark applied" })).toBeInTheDocument();
    cleanup();
    mockFetch({ ...base, "/api/applications/9": { ...DETAIL_FAILED, job: { ...DETAIL_FAILED.job, external_kind: "other", external_url: "https://x.example/j" } } });
    renderAt("/tracker/9");
    expect(await screen.findByText("Apply button not found")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  test("failed offers Mark applied next to Retry", async () => {
    const calls = mockFetch({
      ...base,
      "/api/applications/9": DETAIL_FAILED,
      "POST /api/applications/9/mark-applied": { ...DETAIL_FAILED, status: "applied" },
    });
    renderAt("/tracker/9");
    expect(await screen.findByText("Retry")).toBeInTheDocument();
    await userEvent.click(screen.getByText("Mark applied"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/mark-applied"]));
    expect(await screen.findByText("Marked applied")).toBeInTheDocument();
  });

  test("retry toast reflects a stopped portal", async () => {
    const msg = "Stopped after 3 failures in a row: Unexpected error: x";
    mockFetch({
      ...base,
      "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, health: "error", queued: 1, queue_wait: msg }] } },
      "/api/applications/9": DETAIL_FAILED,
      "POST /api/applications/9/apply": { ...DETAIL_FAILED, status: "queued" },
    });
    renderAt("/tracker/9");
    await userEvent.click(await screen.findByText("Retry"));
    expect(await screen.findByText(`Queued — on hold: ${msg}`)).toBeInTheDocument();
  });

  test("set status posts the outcome", async () => {
    const applied = { ...DETAIL_FAILED, status: "applied", chips: ["applied"], last_error: "" };
    const calls = mockFetch({
      ...base,
      "/api/applications/9": applied,
      "POST /api/applications/9/status": { ...applied, status: "interview", chips: ["interview"] },
    });
    renderAt("/tracker/9");
    await userEvent.click(await screen.findByRole("button", { name: "Set status" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Interview" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/status", { status: "interview" }]));
  });

  const invite = { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null };

  test("invite without external url has no Open job link", async () => {
    mockFetch({
      ...base,
      "/api/applications/9": { ...DETAIL_FAILED, invite, job: { ...DETAIL_FAILED.job, url: "https://www.naukri.com/mnjuser/inbox", external_url: null } },
    });
    renderAt("/tracker/9");
    expect(await screen.findByText("Apply button not found")).toBeInTheDocument();
    expect(screen.queryByText("Open job")).toBeNull();
  });

  test("search job marked by an invite keeps Open job", async () => {
    mockFetch({ ...base, "/api/applications/9": { ...DETAIL_FAILED, invite } });
    renderAt("/tracker/9");
    expect(await screen.findByText("Open job")).toBeInTheDocument();
  });

  test("non-invite keeps Open job", async () => {
    mockFetch({ ...base, "/api/applications/9": DETAIL_FAILED });
    renderAt("/tracker/9");
    expect(await screen.findByText("Open job")).toBeInTheDocument();
  });

  const statusOptions = async (status: string) => {
    cleanup();
    const applied = { ...DETAIL_FAILED, status, chips: [status], last_error: "" };
    mockFetch({ ...base, "/api/applications/9": applied });
    renderAt("/tracker/9");
    await userEvent.click(await screen.findByRole("button", { name: "Set status" }));
    return screen.getAllByRole("menuitem").map((b) => b.textContent);
  };

  test("Set status offers the Tracker's next statuses only", async () => {
    expect(await statusOptions("applied")).toEqual(["Interview", "Rejected", "Offer"]);
    expect(await statusOptions("interview")).toEqual(["Offer", "Rejected"]);
    expect(await statusOptions("offer")).toEqual(["Back to applied"]);
    expect(await statusOptions("rejected")).toEqual(["Back to applied"]);
  });

  test("a status change shows Undo, which restores the previous status", async () => {
    const interview = { ...DETAIL_FAILED, status: "interview", chips: ["interview"], last_error: "" };
    const calls = mockFetch({
      ...base,
      "/api/applications/9": interview,
      "POST /api/applications/9/status": { ...interview, status: "offer", chips: ["offer"] },
    });
    renderAt("/tracker/9");
    await userEvent.click(await screen.findByRole("button", { name: "Set status" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Offer" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/status", { status: "offer" }]));
    const toast = await screen.findByRole("status");
    expect(toast).toHaveTextContent("Moved to Offer");
    await userEvent.click(within(toast).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/9/status", { status: "interview" }]));
  });

  test("a CAPTCHA or email-verification failure offers Open, not Retry", async () => {
    const workday = { ...DETAIL_FAILED.job, external_kind: "workday", external_url: "https://db.wd3.myworkdayjobs.com/job/1" };
    for (const reason of [
      "CAPTCHA on Deutsche Bank \u2014 apply manually",
      "Verify your email for Deutsche Bank: no Workday email within 3 min",
      "Verification link didn't work for Deutsche Bank",
      "Workday still asks to verify the email for Deutsche Bank",
    ]) {
      cleanup();
      mockFetch({ ...base, "/api/applications/9": { ...DETAIL_FAILED, last_error: reason, job: workday } });
      renderAt("/tracker/9");
      expect(await screen.findByText(reason)).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      const open = screen.getByRole("link", { name: "Open" });
      expect(open).toHaveAttribute("href", workday.external_url);
      expect(open).toHaveAttribute("target", "_blank");
      expect(screen.getByRole("button", { name: "Mark applied" })).toBeInTheDocument();
    }
  });

  test("a LinkedIn job on linkedin.com shows Apply with Open on LinkedIn as the secondary action", async () => {
    const li = { ...MATCHED.job, portal: "linkedin", external_kind: "other", external_url: "https://www.linkedin.com/jobs/view/9" };
    await openDetails({ ...MATCHED, id: 11, job: li });
    expect(screen.getByRole("link", { name: "Open on LinkedIn" })).toHaveAttribute("href", li.external_url);
    expect(screen.queryByRole("link", { name: "Company site" })).toBeNull();
    expect(button("Apply")).toBeInTheDocument();
    await openDetails({ ...MATCHED, id: 12, job: { ...li, external_url: "https://jobs.linkedin.com/x" } });
    expect(screen.getByRole("link", { name: "Open on LinkedIn" })).toBeInTheDocument();
    await openDetails({ ...MATCHED, id: 13, job: { ...li, external_url: "https://evil.example/linkedin.com" } });
    expect(screen.getByRole("link", { name: "Company site" })).toBeInTheDocument();
    noButton("Apply");
    expect(button("Mark applied")).toBeInTheDocument();
  });

  test("an Apply with Indeed job is opened on Indeed and marked applied by the owner (no robot)", async () => {
    const ind = { ...MATCHED.job, portal: "indeed", external_kind: "other", external_url: "https://in.indeed.com/job/ai-lead-4e4a" };
    await openDetails({ ...MATCHED, id: 14, job: ind });
    expect(screen.getByRole("link", { name: "Open on Indeed" })).toHaveAttribute("href", ind.external_url);
    noButton("Apply");
    expect(button("Mark applied")).toBeInTheDocument();
  });
});

describe("recruiter email", () => {
  const MAILED = { id: 1, application_id: 5, company: "Zeta", role: "Senior Python Engineer", to_addr: "recruiter@example.com", state: "sent" as const,
    sent_at: "2026-12-11T10:00:00Z", followup_due_at: "2026-12-15T10:00:00Z", followup_sent_at: null, followup_state: "due" as const,
    replied_at: null, reply_snippet: null, error: "", gmail_url: "https://mail.google.com/mail/u/0/#all/t1" };
  const APPLIED: ApplicationDetail = { ...MATCHED, status: "applied", chips: ["applied"], job: { ...MATCHED.job, emails: ["recruiter@example.com"] } };

  test("Compose with AI and Send template email show for an applied job with an address and no mail", async () => {
    await openDetails(APPLIED);
    expect(button("Compose with AI")).toBeInTheDocument();
    expect(button("Send template email")).toBeInTheDocument();
  });

  test("hidden when mail exists, which shows its summary", async () => {
    await openDetails({ ...APPLIED, mail: MAILED });
    noButton("Send template email");
    noButton("Compose with AI");
    expect(screen.getByText(/Sent · to recruiter@example.com/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Gmail" })).toHaveAttribute("href", MAILED.gmail_url);
  });

  test("a 409 shows its detail in a toast", async () => {
    const calls = await openDetails(APPLIED, { "POST /api/applications/5/mail": [409, { detail: "An email was already queued for this job" }] });
    await userEvent.click(button("Send template email"));
    expect(await screen.findByText("An email was already queued for this job")).toBeInTheDocument();
    expect(posts(calls, "/api/applications/5/mail")).toHaveLength(1);
  });
});

describe("Compose with AI", () => {
  const POSTJOB: ApplicationDetail = { ...MATCHED, job: { ...MATCHED.job, portal: "linkedin_posts", external_url: null, emails: ["hr@acme.test", "jobs@acme.test"] } };
  const DRAFT = { to_options: ["hr@acme.test", "jobs@acme.test"], to_addr: "hr@acme.test", subject: "Application for ML Engineer",
    body: "Hello,\nMy resume is attached.\nCurrent CTC: 23\nLinkedIn: [[LinkedIn profile]]\nRegards,\nTest Owner", role: "ML Engineer",
    missing: ["LinkedIn profile"] };

  test("fill the missing detail, pick the address, edit, and send; Send waits for every blank", async () => {
    const calls = await openDetails(POSTJOB, { "POST /api/applications/5/mail/draft": DRAFT,
      "POST /api/applications/5/mail": [201, { id: 1, state: "pending" }] });
    await userEvent.click(button("Compose with AI"));
    const sheet = await screen.findByRole("dialog", { name: "Email the recruiter" });
    expect(await within(sheet).findByRole("button", { name: "Fill in every [[detail]]" })).toBeDisabled();
    await userEvent.type(within(sheet).getByLabelText("LinkedIn profile"), "in/test");
    expect(within(sheet).getByLabelText("Email")).toHaveValue("Hello,\nMy resume is attached.\nCurrent CTC: 23\nLinkedIn: in/test\nRegards,\nTest Owner");
    await userEvent.selectOptions(within(sheet).getByRole("combobox"), "jobs@acme.test");
    await userEvent.click(within(sheet).getByRole("button", { name: "Send email" }));
    await waitFor(() => expect(posts(calls, "/api/applications/5/mail")).toHaveLength(1));
    expect(posts(calls, "/api/applications/5/mail")[0][2]).toEqual({ to_addr: "jobs@acme.test", subject: "Application for ML Engineer",
      body: "Hello,\nMy resume is attached.\nCurrent CTC: 23\nLinkedIn: in/test\nRegards,\nTest Owner", facts: { "LinkedIn profile": "in/test" } });
  });
});

test("Ask about this job opens the chat about this job", async () => {
  const calls = await openDetails(DETAIL_FAILED, { "/api/help": { sections: [] }, "POST /api/help/ask": { answer: "a", sources: [] } });
  await userEvent.click(screen.getByRole("button", { name: "Ask about this job" }));
  const chat = await screen.findByRole("dialog", { name: "Ask about the app" });
  expect(within(chat).getByText(`About: ${DETAIL_FAILED.job.company} – ${DETAIL_FAILED.job.title}`)).toBeInTheDocument();
  await userEvent.type(within(chat).getByRole("textbox", { name: "Your question" }), "Why?{Enter}");
  await within(chat).findByText("a");
  expect(posts(calls, "/api/help/ask")[0][2]).toEqual({ question: "Why?", app_id: DETAIL_FAILED.id });
});

describe("recruiter messages", () => {
  test("the job page lists the site's messages with their links", async () => {
    await openDetails({
      ...MATCHED, id: 21, status: "interview", chips: ["interview"],
      messages: [{ id: 3, portal: "instahyre", application_id: 21, company: "Acme", job_title: "DS", sender: "Riya Recruiter",
        subject: "Interested?", text: "Please complete a questionnaire.", state: "done", sent_at: ago(30),
        links: [{ text: "Click here to open questionnaire", url: "https://www.instahyre.com/questionnaire/1/2" }],
        url: "https://www.instahyre.com/candidate/inbox/1/2/" }],
    });
    const sec = screen.getByRole("region", { name: "Messages" });
    expect(within(sec).getByText("Riya Recruiter")).toBeInTheDocument();
    expect(within(sec).getByText("Please complete a questionnaire.")).toBeInTheDocument();
    expect(within(sec).getByRole("link", { name: "Open questionnaire" })).toHaveAttribute("href", "https://www.instahyre.com/questionnaire/1/2");
    expect(within(sec).getByRole("link", { name: "Open conversation" })).toBeInTheDocument();
  });
});

describe("save for later", () => {
  test("a company-site job can be saved from its page", async () => {
    const calls = await openDetails({ ...MATCHED, id: 31, job: EXTERNAL }, { "PUT /api/applications/31/saved": { ...MATCHED, id: 31, job: EXTERNAL, saved_at: ago(0) } });
    await userEvent.click(button("Save for later"));
    await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/applications/31/saved", { saved: true }]));
  });

  test("any job in Review can be saved (company-site detection can miss), an applied one can't", async () => {
    await openDetails({ ...MATCHED, id: 32 });
    expect(button("Save for later")).toBeInTheDocument();
    await openDetails({ ...MATCHED, id: 33, status: "applied", chips: ["applied"] });
    noButton("Save for later");
  });
});
