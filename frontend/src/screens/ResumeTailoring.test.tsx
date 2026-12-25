import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import type { ApplicationDetail } from "../api/types";
import { CARD_92, HOME_FIXTURE } from "../test/fixtures";
import { mockFetch, renderAt } from "../test/setup";

const BASE = { "/api/me": { email: "a@b.c" }, "/api/home": HOME_FIXTURE };
const V1 = { number: 1, label: null, job_id: null, job_title: null, company: null, created_at: "2026-12-01T00:00:00Z", is_default: true, provider: null, model: null };
const V2 = { number: 2, label: null, job_id: 1, job_title: "Senior Python Engineer", company: "Zeta", created_at: "2026-12-10T00:00:00Z", is_default: false, provider: "openai", model: "gpt-x" };
const DRAFT = { draft_id: "d1", warnings: ["New number: 40%"], changed: [{ before: "Did things", after: "Built APIs" }], pdf_url: "/api/tailor/drafts/d1/pdf" };
const DETAIL: ApplicationDetail = { ...CARD_92, id: 1, status: "matched", events: [], description: "desc" };

const jobRoutes = (extra: Record<string, unknown> = {}) => ({
  ...BASE,
  "/api/applications/1": DETAIL,
  "/api/resume/prompt": { prompt: "Tailor it", is_default: true },
  ...extra,
});

test("AI row never renders a stored key and labels the field Replace key when connected", async () => {
  mockFetch({
    ...BASE,
    "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [], ai: { provider: "openai", model: "gpt-x", connected: true } },
  });
  renderAt("/profile");
  const field = await screen.findByLabelText("Replace key");
  expect(field).toHaveValue("");
  expect(document.body.innerHTML).not.toMatch(/sk-/);
  expect(screen.getByRole("button", { name: "Test" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
});

test("AI row: unconnected shows AI key, Load models puts the key then lists models, key is cleared", async () => {
  const calls = mockFetch({
    ...BASE,
    "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [], ai: { provider: null, model: null, connected: false } },
    "PUT /api/connections/ai": 204,
    "/api/connections/ai/models?provider=gemini": { models: ["g-1", "g-2"] },
  });
  renderAt("/profile");
  await userEvent.selectOptions(await screen.findByLabelText("AI provider", { selector: "select" }), "gemini");
  const key = screen.getByLabelText("AI key");
  await userEvent.type(key, "secret-123");
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(await screen.findByRole("option", { name: "g-2" })).toBeInTheDocument();
  expect(key).toHaveValue("");
  expect(calls).toContainEqual(["PUT", "/api/connections/ai", { provider: "gemini", key: "secret-123" }]);
});

test("AI source: switching to Local keeps the online key, picks the Mac's model and notes it's slower", async () => {
  const calls = mockFetch({
    ...BASE,
    "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [],
      ai: { provider: "gemini", model: "g-1", connected: true, local: { use: false, model: null } } },
    "PUT /api/connections/ai/local": 204,
    "/api/connections/ai/local/models": { models: ["hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M"] },
  });
  renderAt("/profile");
  const local = await screen.findByRole("button", { name: "Local (this Mac)" });
  expect(screen.getByRole("button", { name: "Online" })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText(/free and private, but slower/)).toBeInTheDocument();
  await userEvent.click(local);
  await waitFor(() => expect(calls).toContainEqual(
    ["PUT", "/api/connections/ai/local", { use: true, model: "hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M" }]));
  expect(calls.some(([m, u]) => m === "DELETE" || u === "/api/connections/ai")).toBe(false); // the online key is never touched
});

test("AI source: on Local the online key box is hidden and the Mac's model is shown", async () => {
  mockFetch({
    ...BASE,
    "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [],
      ai: { provider: "gemini", model: "g-1", connected: true, local: { use: true, model: "hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M" } } },
    "/api/connections/ai/local/models": { models: ["hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M"] },
  });
  renderAt("/profile");
  expect(await screen.findByText("Local (this Mac) · gemma-3-4b-it-GGUF:Q4_K_M")).toBeInTheDocument();
  expect(screen.queryByLabelText("Replace key")).not.toBeInTheDocument();
  expect(await screen.findByLabelText("Local model")).toHaveValue("hf.co/ggml-org/gemma-3-4b-it-GGUF:Q4_K_M");
});

test("Tailor flow: generate, preview, save, then the versions list shows the new version", async () => {
  const routes: Record<string, unknown> = jobRoutes({
    "POST /api/jobs/1/tailor": DRAFT,
    "POST /api/tailor/drafts/d1/save": { number: 2 },
    "/api/resume/versions": [V1],
  });
  const calls = mockFetch(routes);
  renderAt("/job/1");
  await userEvent.click(await screen.findByRole("button", { name: "Tailor resume" }));
  const dialog = await screen.findByRole("dialog", { name: "Tailor resume" });
  expect(within(dialog).getByText("Usually 10–40 s")).toBeInTheDocument();
  await waitFor(() => expect(within(dialog).getByLabelText("Prompt")).toHaveValue("Tailor it"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Generate" }));
  expect(await within(dialog).findByTitle("Tailored resume preview")).toHaveAttribute("src", DRAFT.pdf_url);
  expect(within(dialog).getByRole("link", { name: "Open full PDF" })).toHaveAttribute("href", DRAFT.pdf_url);
  expect(within(dialog).getByText("New number: 40%")).toBeInTheDocument();
  expect(within(dialog).getByText("Built APIs")).toBeInTheDocument();
  expect(calls).toContainEqual(["POST", "/api/jobs/1/tailor", { prompt: "Tailor it" }]);

  routes["/api/resume/versions"] = [V1, V2];
  await userEvent.click(within(dialog).getByRole("button", { name: "Save as version" }));
  expect(await screen.findByText("Saved as v2")).toBeInTheDocument();
  expect(calls).toContainEqual(["POST", "/api/tailor/drafts/d1/save"]);

  cleanup();
  mockFetch({ ...BASE, "/api/resume/versions": [V1, V2], "/api/resume/prompt": { prompt: "Tailor it", is_default: true } });
  renderAt("/profile/resume");
  expect(await screen.findByText(/v2 · Senior Python Engineer · Zeta/)).toBeInTheDocument();
  expect(screen.getByText("In use")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Use v2" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete v1" })).toBeNull();
});

test("Naukri jobs show the note in the Tailor sheet", async () => {
  mockFetch(jobRoutes());
  renderAt("/job/1");
  await userEvent.click(await screen.findByRole("button", { name: "Tailor resume" }));
  expect(await screen.findByText(/Naukri uses the resume on your Naukri profile; this version is used for Workday and LinkedIn applications\./)).toBeInTheDocument();
});

test("a 409 from Generate shows the connect hint", async () => {
  mockFetch(jobRoutes({ "POST /api/jobs/1/tailor": [409, { detail: "Connect an AI provider in Profile › Email & AI" }] }));
  renderAt("/job/1");
  await userEvent.click(await screen.findByRole("button", { name: "Tailor resume" }));
  await userEvent.click(await screen.findByRole("button", { name: "Generate" }));
  expect(await screen.findByText(/Connect an AI provider in Profile › Email & AI/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open Email & AI" })).toBeInTheDocument();
});

test("prompt editor saves and resets the default prompt", async () => {
  const calls = mockFetch({ ...BASE, "/api/resume/versions": [V1], "/api/resume/prompt": { prompt: "Old", is_default: false }, "PUT /api/resume/prompt": 204 });
  renderAt("/profile/resume");
  const box = await screen.findByRole("textbox", { name: "Default prompt" });
  await userEvent.clear(box);
  await userEvent.type(box, "New one");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/resume/prompt", { prompt: "New one" }]));
  await userEvent.click(screen.getByRole("button", { name: "Reset" }));
  await waitFor(() => expect(calls).toContainEqual(["PUT", "/api/resume/prompt", { prompt: null }]));
});


test("an applied job does not offer Tailor resume", async () => {
  mockFetch(jobRoutes({ "/api/applications/1": { ...DETAIL, status: "applied" } }));
  renderAt("/job/1");
  await screen.findByText(DETAIL.job.title);
  expect(screen.queryByRole("button", { name: "Tailor resume" })).not.toBeInTheDocument();
});

test("a new resume is uploaded as it is and shown as the one in use", async () => {
  const routes: Record<string, unknown> = { ...BASE, "/api/resume/versions": [V1], "/api/resume/prompt": { prompt: "P", is_default: true } };
  mockFetch(routes);
  const fetched = globalThis.fetch;
  const post = vi.fn();
  globalThis.fetch = ((url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method !== "POST") return fetched(url, init);
    post(String(url), init);
    routes["/api/resume/versions"] = [{ ...V1, is_default: false }, { ...V1, number: 2, label: "CV é", is_default: true }];
    return Promise.resolve(new Response(JSON.stringify({ number: 2, readable: true }), { status: 201 }));
  }) as typeof fetch;
  renderAt("/profile/resume");
  await screen.findByText(/^v1 ·/);
  const file = new File(["%PDF-1.4"], "CV é.pdf", { type: "application/pdf" });
  await userEvent.upload(screen.getByLabelText("Upload new resume"), file);
  expect(await screen.findByText("Uploaded as v2. JobiFy uses it from the next application.")).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith("/api/resume/versions", expect.objectContaining({
    body: file, headers: { "Content-Type": "application/pdf", "X-File-Name": "CV%20%C3%A9.pdf" } }));
  expect(await screen.findByText("v2 · CV é")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Use v1" })).toBeInTheDocument();
});

test("a refused resume says why", async () => {
  mockFetch({ ...BASE, "/api/resume/versions": [V1], "/api/resume/prompt": { prompt: "P", is_default: true },
    "POST /api/resume/versions": [400, { detail: "That isn't a PDF JobiFy can open." }] });
  renderAt("/profile/resume");
  await screen.findByText(/^v1 ·/);
  await userEvent.upload(screen.getByLabelText("Upload new resume"), new File(["x"], "x.pdf", { type: "application/pdf" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("That isn't a PDF JobiFy can open.");
});
