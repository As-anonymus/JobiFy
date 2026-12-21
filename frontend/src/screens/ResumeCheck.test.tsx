import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { HOME_FIXTURE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const V1 = { number: 1, label: null, job_id: null, job_title: null, company: null, created_at: "2026-12-01T00:00:00Z", is_default: true, provider: null, model: null };
const check = (key: string, label: string, status: string, points: number, max: number, fix: string | null) =>
  ({ key, label, status, points, max_points: max, fix });
const EXTRACTED = {
  name: "Jane Doe", contact: ["jane@example.com"], words: 480, pages: 1, skills: ["Python", "SQL"], raw_text: "RAW RESUME TEXT",
  sections: [{ title: "Experience", items: [{ heading: "Acme Retail", dates: "Jan 2021 – Present", bullets: 4 }] }],
};
const GENERAL = {
  score: 86, format_score: 86, coverage: null, matched: [], missing: [], version: 1, extracted: EXTRACTED,
  checks: [check("readable", "Text is readable", "pass", 20, 20, null),
    check("numbers", "Results with numbers", "warn", 8, 15, "Add results with numbers to more bullets.")],
};
const AGAINST = { ...GENERAL, score: 75, coverage: 67, matched: ["Python", "SQL"], missing: ["Kubernetes"] };
const TURN = {
  reply: "Added numbers to two bullets.", score: { ...GENERAL, score: 91, format_score: 91 },
  changed: [{ before: "Built a model", after: "Built a model that cut stock outs by 23%" }],
  warnings: ["New term: Kubernetes"], pdf_url: "/api/resume-check/chat/c1/pdf?v=1", turns: 1,
};
const BASE = {
  "/api/me": { email: "o@example.com" }, "/api/home": HOME_FIXTURE, "/api/resume/versions": [V1],
  "POST /api/resume-check/score": GENERAL,
};

test("the Resume tab scores the default resume and lists each check with its fix", async () => {
  mockFetch(BASE);
  renderAt("/resume");
  expect(await screen.findByLabelText("Score 86 out of 100")).toBeInTheDocument();
  expect(screen.getByText("Results with numbers")).toBeInTheDocument();
  expect(screen.getByText("Add results with numbers to more bullets.")).toBeInTheDocument();
  const nav = screen.getByRole("navigation", { name: "Main" });
  expect(within(nav).getByRole("link", { name: "Resume" })).toHaveAttribute("href", "/resume");
});

test("against a job: pick one and see keyword coverage and missing keywords", async () => {
  const calls = mockFetch({ ...BASE, "/api/resume-check/jobs?q=": [], "/api/resume-check/jobs?q=zeta": [{ app_id: 5, title: "ML Engineer", company: "Zeta" }] });
  renderAt("/resume");
  await screen.findByLabelText("Score 86 out of 100");
  await userEvent.click(screen.getByRole("button", { name: "Against a job" }));
  await userEvent.type(screen.getByLabelText("Search your jobs"), "zeta");
  mockFetch({ ...BASE, "POST /api/resume-check/score": AGAINST, "/api/resume-check/jobs?q=zeta": [{ app_id: 5, title: "ML Engineer", company: "Zeta" }] });
  await userEvent.click(await screen.findByRole("button", { name: "ML Engineer · Zeta" }));
  expect(await screen.findByText("Keywords 67%")).toBeInTheDocument();
  expect(screen.getByText("Kubernetes")).toBeInTheDocument();
  expect(calls.some(([m, p]) => m === "GET" && p === "/api/resume-check/jobs?q=zeta")).toBe(true);
});

test("What we read opens to show sections, skills and the raw text", async () => {
  mockFetch(BASE);
  renderAt("/resume");
  await userEvent.click(await screen.findByText("What we read from your resume"));
  expect(screen.getByText("Acme Retail")).toBeVisible();
  expect(screen.getByText("RAW RESUME TEXT")).toBeInTheDocument();
});

test("Ask AI to do this sends the suggestion to the chat and shows the reply and new score", async () => {
  const calls = mockFetch({
    ...BASE,
    "POST /api/resume-check/suggest": { suggestions: [{ title: "Quantify bullets", detail: "Add numbers." }] },
    "POST /api/resume-check/chat": { session_id: "c1" },
    "POST /api/resume-check/chat/c1": TURN,
  });
  renderAt("/resume");
  await userEvent.click(await screen.findByRole("button", { name: "Get AI suggestions" }));
  await userEvent.click(await screen.findByRole("button", { name: "Ask AI to do this: Quantify bullets" }));
  expect(await screen.findByText("Added numbers to two bullets.")).toBeInTheDocument();
  expect(screen.getByLabelText("Score 91 out of 100")).toBeInTheDocument();
  expect(screen.getByText("New term: Kubernetes")).toBeInTheDocument();
  expect(calls).toContainEqual(["POST", "/api/resume-check/chat/c1", { message: "Quantify bullets: Add numbers.", from_suggestion: true }]);
});

test("Update confirms with the warnings, saves once and says which version", async () => {
  const calls = mockFetch({
    ...BASE,
    "POST /api/resume-check/chat": { session_id: "c1" },
    "POST /api/resume-check/chat/c1": TURN,
    "POST /api/resume-check/chat/c1/update": { number: 3 },
  });
  const confirm = vi.fn((_message: string) => true);
  vi.stubGlobal("confirm", confirm);
  renderAt("/resume");
  await screen.findByLabelText("Score 86 out of 100");
  await userEvent.type(screen.getByLabelText("Ask the AI to change your resume"), "add numbers");
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  await screen.findByText("Added numbers to two bullets.");
  await userEvent.click(screen.getByRole("button", { name: "Update" }));
  expect(confirm.mock.calls[0][0]).toMatch(/Robots will upload this resume from now on/);
  expect(confirm.mock.calls[0][0]).toMatch(/New term: Kubernetes/);
  expect(await screen.findByText("Saved as v3 and set as default")).toBeInTheDocument();
  expect(calls.filter(([m, p]) => m === "POST" && p === "/api/resume-check/chat/c1/update")).toHaveLength(1);
  expect(screen.getByRole("link", { name: "Export" })).toHaveAttribute("href", "/api/resume-check/chat/c1/pdf?download=1");
});

test("an expired chat clears and says to start again", async () => {
  mockFetch({
    ...BASE,
    "POST /api/resume-check/chat": { session_id: "c1" },
    "POST /api/resume-check/chat/c1": [410, { detail: "Chat expired — start again" }],
  });
  renderAt("/resume");
  await screen.findByLabelText("Score 86 out of 100");
  await userEvent.type(screen.getByLabelText("Ask the AI to change your resume"), "shorter");
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("Chat expired — start again")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Update" })).toBeNull());
});

test("Update on an expired chat clears the draft and says to start again", async () => {
  mockFetch({
    ...BASE,
    "POST /api/resume-check/chat": { session_id: "c1" },
    "POST /api/resume-check/chat/c1": TURN,
    "POST /api/resume-check/chat/c1/update": [410, { detail: "Chat expired — start again" }],
  });
  vi.stubGlobal("confirm", vi.fn(() => true));
  renderAt("/resume");
  await screen.findByLabelText("Score 86 out of 100");
  await userEvent.type(screen.getByLabelText("Ask the AI to change your resume"), "add numbers");
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  await userEvent.click(await screen.findByRole("button", { name: "Update" }));
  expect(await screen.findByText("Chat expired — start again")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("link", { name: "Export" })).toBeNull());
});
