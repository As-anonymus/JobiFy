import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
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

test("AI row: Local (on this Mac) asks for no key and lists the Mac's models", async () => {
  const calls = mockFetch({
    ...BASE,
    "/api/connections": { google: true, gmail: { connected: true }, workday_tenants: [], ai: { provider: null, model: null, connected: false } },
    "PUT /api/connections/ai": 204,
    "/api/connections/ai/models?provider=local": { models: ["gemma-small"] },
  });
  renderAt("/profile");
  await userEvent.selectOptions(await screen.findByLabelText("AI provider", { selector: "select" }), "local");
  expect(screen.queryByLabelText("AI key")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Load models" }));
  expect(await screen.findByRole("option", { name: "gemma-small" })).toBeInTheDocument();
  expect(calls).toContainEqual(["PUT", "/api/connections/ai", { provider: "local" }]);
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
  expect(screen.getByText("Default")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Make v2 default" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete v1" })).toBeNull();
});

test("Naukri jobs show the note in the Tailor sheet", async () => {
  mockFetch(jobRoutes());
  renderAt("/job/1");
  await userEvent.click(await screen.findByRole("button", { name: "Tailor resume" }));
  expect(await screen.findByText(/Naukri uses the resume on your Naukri profile; this version is used for Workday and LinkedIn applications\./)).toBeInTheDocument();
});

test("a 409 from Generate shows the connect hint", async () => {
  mockFetch(jobRoutes({ "POST /api/jobs/1/tailor": [409, { detail: "Connect an AI provider in Profile › Connections" }] }));
  renderAt("/job/1");
  await userEvent.click(await screen.findByRole("button", { name: "Tailor resume" }));
  await userEvent.click(await screen.findByRole("button", { name: "Generate" }));
  expect(await screen.findByText(/Connect an AI provider in Profile › Connections/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open Connections" })).toBeInTheDocument();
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
