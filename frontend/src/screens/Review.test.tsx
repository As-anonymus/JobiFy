import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { CARD_60, CARD_92, CARD_NEEDS_ANSWER, HOME_FIXTURE, NAUKRI_PORTAL } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const base = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };

describe("Review", () => {
  test("skip removes card and calls API", async () => {
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [CARD_92, CARD_60], needs_answer: [] },
      "POST /api/applications/1/skip": { ...CARD_92, status: "skipped" },
    });
    renderAt("/review");
    await userEvent.click((await screen.findAllByText("Skip"))[0]);
    await waitFor(() => expect(screen.queryByText(CARD_92.job.title)).toBeNull());
    expect(calls).toContainEqual(["POST", "/api/applications/1/skip"]);
    await waitFor(() => expect(calls.filter((c) => c[1] === "/api/home").length).toBeGreaterThan(1));
  });

  test("failed mark-applied restores card and toasts", async () => {
    mockFetch({
      ...base,
      "/api/review": { ready: [CARD_60], needs_answer: [] },
      "POST /api/applications/2/mark-applied": [409, { detail: "Cannot change from skipped" }],
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Mark applied"));
    expect(await screen.findByText("Cannot change from skipped")).toBeInTheDocument();
    expect(screen.getByText(CARD_60.job.title)).toBeInTheDocument();
  });

  test("job chips show proper-case labels", async () => {
    mockFetch({ ...base, "/api/review": { ready: [CARD_92], needs_answer: [] } });
    renderAt("/review");
    expect(await screen.findByText("Naukri")).toBeInTheDocument();
    expect(screen.getByText("Hybrid")).toBeInTheDocument();
    expect(screen.getByText("Full-time")).toBeInTheDocument();
  });

  test("external job shows company site link and mark applied", async () => {
    mockFetch({ ...base, "/api/review": { ready: [CARD_60], needs_answer: [] } });
    renderAt("/review");
    const a = (await screen.findByText("Company site")).closest("a");
    expect(a).toHaveAttribute("href", CARD_60.job.external_url);
    expect(screen.getByText("Mark applied")).toBeInTheDocument();
    expect(screen.queryByText("Apply")).toBeNull();
  });

  test("apply queues and toasts", async () => {
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [CARD_92], needs_answer: [] },
      "POST /api/applications/1/apply": { ...CARD_92, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Apply"));
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
    expect(calls).toContainEqual(["POST", "/api/applications/1/apply"]);
    await waitFor(() => expect(calls.filter((c) => c[1] === "/api/review").length).toBeGreaterThan(1));
  });

  test("title links to the posting", async () => {
    mockFetch({ ...base, "/api/review": { ready: [CARD_92], needs_answer: [] } });
    renderAt("/review");
    const a = (await screen.findByText(CARD_92.job.title)).closest("a");
    expect(a).toHaveAttribute("href", CARD_92.job.url);
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener");
  });

  test("needs answer renders choice pills and posts answers", async () => {
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [], needs_answer: [CARD_NEEDS_ANSWER] },
      "POST /api/applications/3/answers": { ...CARD_NEEDS_ANSWER, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    expect(screen.getByText("Saved to your answer bank")).toBeInTheDocument();
    await userEvent.click(screen.getByText("30 days"));
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "40");
    await userEvent.click(screen.getByText("Save & Apply"));
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/3/answers", {
        answers: [{ question: "Notice period?", answer: "30 days" }, { question: "Expected CTC (LPA)", answer: "40" }],
      }]),
    );
    expect(await screen.findByText("Queued — applying on the Mac")).toBeInTheDocument();
  });

  test("date questions show a picker of their granularity and post ISO answers", async () => {
    const card = {
      ...CARD_NEEDS_ANSWER,
      pending_questions: [
        { text: "Work Experience — From", kind: "date", options: ["month"] },
        { text: "Date of birth", kind: "date", options: ["date"] },
        { text: "Education — To", kind: "date", options: ["year"] },
      ],
    };
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [], needs_answer: [card] },
      "POST /api/applications/3/answers": { ...card, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    const month = screen.getByLabelText("Work Experience — From") as HTMLInputElement;
    const day = screen.getByLabelText("Date of birth") as HTMLInputElement;
    const year = screen.getByLabelText("Education — To") as HTMLInputElement;
    expect(month.type).toBe("month");
    expect(day.type).toBe("date");
    expect(year.inputMode).toBe("numeric");
    const save = screen.getByText("Save & Apply");
    fireEvent.change(month, { target: { value: "2023-07" } });
    fireEvent.change(day, { target: { value: "1990-01-31" } });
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
    const card = { ...CARD_NEEDS_ANSWER, pending_questions: [{ text: "Education — To", kind: "date", options: ["year"] }] };
    mockFetch({ ...base, "/api/review": { ready: [], needs_answer: [card] } });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    await userEvent.type(screen.getByLabelText("Education — To"), "201");
    expect(screen.getByText("Save & Apply")).toBeDisabled();
  });

  test("save and apply disabled until all answered", async () => {
    mockFetch({ ...base, "/api/review": { ready: [], needs_answer: [CARD_NEEDS_ANSWER] } });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    const save = screen.getByText("Save & Apply");
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByText("Immediate"));
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Expected CTC (LPA)"), "40");
    expect(save).toBeEnabled();
  });

  test("external job shows company-site chip and Company site uses external_url in a new tab", async () => {
    mockFetch({
      ...base,
      "/api/review": { ready: [{ ...CARD_60, job: { ...CARD_60.job, external_kind: "other", external_url: "https://careers.x.com/a" } }], needs_answer: [] },
    });
    renderAt("/review");
    expect(await screen.findByText("Apply on company site")).toBeInTheDocument();
    const a = screen.getByText("Company site").closest("a");
    expect(a).toHaveAttribute("href", "https://careers.x.com/a");
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", "noopener noreferrer");
  });

  test("Naukri to Workday job offers Apply, which the app does itself", async () => {
    const card = { ...CARD_60, job: { ...CARD_60.job, external_kind: "workday", external_url: "https://x.wd3.myworkdayjobs.com/S/job/A_1" } };
    const calls = mockFetch({ ...base, "/api/review": { ready: [card], needs_answer: [] }, [`POST /api/applications/${card.id}/apply`]: { ...card, status: "queued" } });
    renderAt("/review");
    await userEvent.click(await screen.findByRole("button", { name: "Apply" }));
    await waitFor(() => expect(calls).toContainEqual(["POST", `/api/applications/${card.id}/apply`]));
    expect(screen.getByText("Company site").closest("a")).toHaveAttribute("href", "https://x.wd3.myworkdayjobs.com/S/job/A_1");
    expect(screen.queryByText("Mark applied")).toBeNull();
  });

  test("segmented control switches lists; empty state shows next scan", async () => {
    mockFetch({ ...base, "/api/review": { ready: [], needs_answer: [CARD_60] } });
    renderAt("/review");
    expect(await screen.findByText("Needs answer · 1")).toBeInTheDocument();
    expect(await screen.findByText(/No new matches\. Next scan in \d+ min\./)).toBeInTheDocument();
    await userEvent.click(screen.getByText("Needs answer · 1"));
    expect(screen.getByText(CARD_60.job.title)).toBeInTheDocument();
  });

  test("empty state says an overdue scan is overdue", async () => {
    const overdue = { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, next_scan_at: new Date(Date.now() - 60000).toISOString() }] } };
    mockFetch({ ...base, "/api/home": overdue, "/api/review": { ready: [], needs_answer: [] } });
    renderAt("/review");
    expect(await screen.findByText("No new matches. Scan overdue.")).toBeInTheDocument();
  });

  test("multi-select sends an array", async () => {
    const card = { ...CARD_NEEDS_ANSWER, id: 5, pending_questions: [{ text: "Skills?", kind: "multi", options: ["Go", "Rust", "Python"] }] };
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [], needs_answer: [card] },
      "POST /api/applications/5/answers": { ...card, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    await userEvent.click(screen.getByText("Go"));
    await userEvent.click(screen.getByText("Python"));
    await userEvent.click(screen.getByText("Save & Apply"));
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/5/answers", { answers: [{ question: "Skills?", answer: ["Go", "Python"] }] }]),
    );
  });
});

describe("Review needs answer escape hatches", () => {
  test.each([
    ["Skip", "skip"],
    ["Applied on Naukri", "mark-applied"],
  ])("%s on a needs-answer card calls %s", async (label, action) => {
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [], needs_answer: [CARD_NEEDS_ANSWER] },
      [`POST /api/applications/3/${action}`]: { ...CARD_NEEDS_ANSWER, status: "skipped" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    await userEvent.click(screen.getByText(label));
    await waitFor(() => expect(calls).toContainEqual(["POST", `/api/applications/3/${action}`]));
    await waitFor(() => expect(screen.queryByText("Notice period?")).toBeNull());
  });

  test("a choice question without options is answered as text", async () => {
    const card = { ...CARD_NEEDS_ANSWER, pending_questions: [{ text: "Shift?", kind: "choice", options: [] }] };
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [], needs_answer: [card] },
      "POST /api/applications/3/answers": { ...card, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Needs answer · 1"));
    await userEvent.type(screen.getByLabelText("Shift?"), "Day");
    await userEvent.click(screen.getByText("Save & Apply"));
    await waitFor(() =>
      expect(calls).toContainEqual(["POST", "/api/applications/3/answers", { answers: [{ question: "Shift?", answer: "Day" }] }]),
    );
  });

  test("apply toast says when the queue is holding", async () => {
    mockFetch({
      ...base,
      "/api/home": { ...HOME_FIXTURE, worker: { paused: false, portals: [{ ...NAUKRI_PORTAL, queued: 1, queue_wait: "Outside active hours" }] } },
      "/api/review": { ready: [CARD_92], needs_answer: [] },
      "POST /api/applications/1/apply": { ...CARD_92, status: "queued" },
    });
    renderAt("/review");
    await userEvent.click(await screen.findByText("Apply"));
    expect(await screen.findByText("Queued — will apply in active hours")).toBeInTheDocument();
  });

  test("form invite shows Open form and Mark applied, no Apply", async () => {
    const card = { ...CARD_92, invite: { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null } };
    const calls = mockFetch({
      ...base,
      "/api/review": { ready: [card], needs_answer: [] },
      "POST /api/applications/1/mark-applied": { ...card, status: "applied" },
    });
    renderAt("/review");
    const a = (await screen.findByText("Open form")).closest("a");
    expect(a).toHaveAttribute("href", "https://forms.example/x");
    expect(a).toHaveAttribute("target", "_blank");
    expect(a).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(screen.queryByText("Apply")).toBeNull();
    await userEvent.click(screen.getByText("Mark applied"));
    await waitFor(() => expect(calls).toContainEqual(["POST", "/api/applications/1/mark-applied"]));
  });

  test("form invite with non-https url shows no link", async () => {
    const card = { ...CARD_92, invite: { kind: "form" as const, source: "pro", form_url: "javascript:alert(1)", message: "", reply_to: null } };
    mockFetch({ ...base, "/api/review": { ready: [card], needs_answer: [] } });
    renderAt("/review");
    await screen.findByText("Mark applied");
    expect(screen.queryByText("Open form")).toBeNull();
  });

  test("mail invite shows message and mailto", async () => {
    const message = "Line1\nLine2\nLine3\nLine4\nLine5 <b>x</b>";
    const card = { ...CARD_92, invite: { kind: "mail" as const, source: "nvite", form_url: null, message, reply_to: "hr@acme.com" } };
    mockFetch({ ...base, "/api/review": { ready: [card], needs_answer: [] } });
    renderAt("/review");
    expect(await screen.findByText("hr@acme.com")).toHaveAttribute("href", "mailto:hr@acme.com");
    expect(screen.getByText(/Line4/)).toBeInTheDocument();
    expect(screen.queryByText(/Line5/)).toBeNull();
    await userEvent.click(screen.getByText("Show more"));
    expect(screen.getByText(/Line5 <b>x<\/b>/)).toBeInTheDocument();
    expect(screen.getByText("Mark applied")).toBeInTheDocument();
    expect(screen.queryByText("Apply")).toBeNull();
  });

  test("direct invite keeps Apply and Skip", async () => {
    const card = { ...CARD_92, invite: { kind: "direct" as const, source: "pro", form_url: null, message: "", reply_to: null } };
    mockFetch({ ...base, "/api/review": { ready: [card], needs_answer: [] } });
    renderAt("/review");
    expect(await screen.findByText("Apply")).toBeInTheDocument();
    expect(screen.getByText("Skip")).toBeInTheDocument();
  });

  test("malformed reply_to gets no mailto link", async () => {
    const card = { ...CARD_92, invite: { kind: "mail" as const, source: "pro", form_url: null, message: "hi", reply_to: "a@b.com?bcc=x@y.com" } };
    mockFetch({ ...base, "/api/review": { ready: [card], needs_answer: [] } });
    renderAt("/review");
    const el = await screen.findByText("a@b.com?bcc=x@y.com");
    expect(el.closest("a")).toBeNull();
  });

  test("needs_answer form invite shows invite actions, not Save & Apply", async () => {
    const card = { ...CARD_NEEDS_ANSWER, invite: { kind: "form" as const, source: "pro", form_url: "https://forms.example/x", message: "", reply_to: null } };
    mockFetch({ ...base, "/api/review": { ready: [], needs_answer: [card] } });
    renderAt("/review");
    await userEvent.click(await screen.findByText(/Needs answer/));
    expect(await screen.findByText("Open form")).toBeInTheDocument();
    expect(screen.queryByText(/Save & Apply/)).toBeNull();
  });
});
